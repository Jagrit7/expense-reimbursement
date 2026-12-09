from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, Max, OuterRef, Q, Sum
from django.utils import timezone

from .models import Action, AlertDismissal, Report, ReportApprover, ReportEvent, Status


class RuleError(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def visible_reports(user):
    if user.is_approver:
        return Report.objects.filter(Q(owner=user) | ~Q(status=Status.DRAFT))
    return Report.objects.filter(owner=user)


def _lock(report):
    # Re-read under a row lock so a concurrent change can't slip in between the check and the write.
    return Report.objects.select_for_update().get(pk=report.pk)


def check_editable(report, user):
    if report.owner_id != user.pk:
        raise RuleError("Only the report's owner can change it.", "not_owner")
    if report.status != Status.DRAFT:
        raise RuleError("This report can only be changed while it is a draft.", "wrong_status")


def _lock_editable(report, user):
    report = _lock(report)
    check_editable(report, user)
    return report


@transaction.atomic
def update_report(form, user):
    _lock_editable(form.instance, user)
    # update_fields so a status or total read before the lock is never written back.
    form.instance.save(update_fields=["title", "period_start", "period_end", "updated_at"])


@transaction.atomic
def save_line(report, form, user):
    report = _lock_editable(report, user)
    line = form.save(commit=False)
    line.report = report
    line.save()
    _recalculate_total(report)


@transaction.atomic
def delete_line(line, user):
    report = _lock_editable(line.report, user)
    line.delete()
    _recalculate_total(report)


@transaction.atomic
def set_approvers(report, user, approvers):
    report = _lock_editable(report, user)
    if any(not approver.is_approver or approver.pk == report.owner_id for approver in approvers):
        raise RuleError("Approvers must have the approver role and can't be the report's owner.", "invalid_approver")
    report.approvers.set(approvers)


def _recalculate_total(report):
    report.total_cents = report.lines.aggregate(total=Sum("amount_cents"))["total"] or 0
    report.save(update_fields=["total_cents", "updated_at"])


def _lock_for_archiving(report, user):
    report = _lock(report)
    if report.owner_id != user.pk:
        raise RuleError("Only the report's owner can archive or restore it.", "not_owner")
    if report.status == Status.SUBMITTED:
        raise RuleError("A submitted report can't be archived or restored while it awaits a decision.", "wrong_status")
    return report


@transaction.atomic
def archive_report(report, user):
    report = _lock_for_archiving(report, user)
    if report.archived_at:
        raise RuleError("This report is already archived.", "already_archived")
    report.archived_at = timezone.now()
    report.save(update_fields=["archived_at", "updated_at"])
    ReportEvent.objects.create(report=report, actor=user, action=Action.ARCHIVE)


@transaction.atomic
def restore_report(report, user):
    report = _lock_for_archiving(report, user)
    if not report.archived_at:
        raise RuleError("This report isn't archived.", "not_archived")
    report.archived_at = None
    report.save(update_fields=["archived_at", "updated_at"])
    ReportEvent.objects.create(report=report, actor=user, action=Action.RESTORE)


# action: (required status, new status, how the refusal message names the move)
MOVES = {
    Action.SUBMIT: (Status.DRAFT, Status.SUBMITTED, "submitted"),
    Action.APPROVE: (Status.SUBMITTED, Status.APPROVED, "approved"),
    Action.REJECT: (Status.SUBMITTED, Status.DRAFT, "rejected"),
    Action.MARK_PAID: (Status.APPROVED, Status.PAID, "marked paid"),
}


@transaction.atomic
def transition(report, action, user, reason=None):
    if action not in MOVES:
        raise RuleError(f"Unknown action: {action}.", "unknown_action")
    from_status, to_status, verb = MOVES[action]
    report = _lock(report)

    if action == Action.SUBMIT:
        if report.owner_id != user.pk:
            raise RuleError("Only the report's owner can submit it.", "not_owner")
    else:
        if not user.is_approver:
            raise RuleError("Only approvers can do this.", "not_approver")
        if report.owner_id == user.pk:
            raise RuleError("You can't decide on or pay your own report; another approver must.", "own_report")
        if action in (Action.APPROVE, Action.REJECT) and not ReportApprover.objects.filter(
            report=report, approver=user
        ).exists():
            raise RuleError("Only an approver assigned to this report can approve or reject it.", "not_assigned")

    if report.status != from_status:
        raise RuleError(
            f"Only {from_status.label.lower()} reports can be {verb} — this one is {report.get_status_display().lower()}.",
            "wrong_status",
        )

    if action == Action.SUBMIT:
        if report.archived_at:
            raise RuleError("Restore this report before submitting it.", "archived")
        if not report.lines.exists():
            raise RuleError("Add at least one expense line before submitting.", "no_lines")
        if not report.approvers.exists():
            raise RuleError("Assign at least one approver before submitting.", "no_approvers")
        report.submitted_at = timezone.now()
    if action == Action.REJECT and not (reason or "").strip():
        raise RuleError("A reason is required to reject a report.", "reason_required")

    report.status = to_status
    report.save(update_fields=["status", "submitted_at", "updated_at"])
    ReportEvent.objects.create(
        report=report,
        actor=user,
        action=action,
        from_status=from_status,
        to_status=to_status,
        body=reason.strip() if action == Action.REJECT else None,
    )
    return report


def bulk_transition(report_ids, action, user, reason=None):
    # Not atomic as a whole: each transition() commits on its own, so one refusal never undoes the others.
    reports = visible_reports(user).in_bulk(report_ids)
    results = []
    for pk in report_ids:
        report = reports.get(pk)
        try:
            if report is None:
                raise RuleError("This report was not found.", "not_found")
            transition(report, action, user, reason)
            error = None
        except RuleError as refusal:
            error = refusal
        results.append((pk, report, error))
    return results


def reimbursements_due():
    # Archived reports are included: archiving hides a report from its owner, the money is still owed.
    return (
        Report.objects.filter(status=Status.APPROVED)
        .select_related("owner")
        .annotate(approved_at=Max("events__created_at", filter=Q(events__action=Action.APPROVE)))
        .order_by("approved_at", "pk")
    )


def add_comment(report, user, body):
    if not visible_reports(user).filter(pk=report.pk).exists():
        raise RuleError("You can't comment on this report.", "not_visible")
    if not body.strip():
        raise RuleError("A comment can't be empty.", "comment_required")
    ReportEvent.objects.create(report=report, actor=user, action=Action.COMMENT, body=body.strip())


def alerts(user):
    if not user.is_approver:
        return Report.objects.none()
    now = timezone.now()
    # A dismissal from before the latest submission belongs to an earlier round and doesn't count.
    recent_dismissal = AlertDismissal.objects.filter(
        report=OuterRef("pk"),
        approver=user,
        dismissed_at__gt=OuterRef("submitted_at"),
    ).filter(dismissed_at__gt=now - timedelta(days=settings.ALERT_REAPPEAR_DAYS))
    return (
        user.assigned_reports.filter(
            status=Status.SUBMITTED, submitted_at__lt=now - timedelta(days=settings.ALERT_STALE_DAYS)
        )
        .filter(~Exists(recent_dismissal))
        .select_related("owner")
        .order_by("submitted_at", "pk")
    )


def dismiss_alert(report, user):
    if not user.is_approver:
        raise RuleError("Only approvers can dismiss alerts.", "not_approver")
    if not ReportApprover.objects.filter(report=report, approver=user).exists():
        raise RuleError("Only an approver assigned to this report can dismiss its alert.", "not_assigned")
    if not alerts(user).filter(pk=report.pk).exists():
        raise RuleError("This report has no alert to dismiss.", "no_alert")
    AlertDismissal.objects.create(report=report, approver=user)
