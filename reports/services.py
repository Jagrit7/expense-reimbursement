from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import Action, Report, ReportEvent, Status


class RuleError(Exception):
    pass


def visible_reports(user):
    return Report.objects.filter(owner=user)


def _lock(report):
    # Re-read under a row lock so a concurrent change can't slip in between the check and the write.
    return Report.objects.select_for_update().get(pk=report.pk)


def check_draft(report):
    if report.status != Status.DRAFT:
        raise RuleError("This report can only be changed while it is a draft.")


def _lock_draft(report):
    report = _lock(report)
    check_draft(report)
    return report


@transaction.atomic
def update_report(form):
    _lock_draft(form.instance)
    # update_fields so a status or total read before the lock is never written back.
    form.instance.save(update_fields=["title", "period_start", "period_end", "updated_at"])


@transaction.atomic
def save_line(report, form):
    report = _lock_draft(report)
    line = form.save(commit=False)
    line.report = report
    line.save()
    _recalculate_total(report)


@transaction.atomic
def delete_line(line):
    report = _lock_draft(line.report)
    line.delete()
    _recalculate_total(report)


def _recalculate_total(report):
    report.total_cents = report.lines.aggregate(total=Sum("amount_cents"))["total"] or 0
    report.save(update_fields=["total_cents", "updated_at"])


def _lock_for_archiving(report, user):
    report = _lock(report)
    if report.owner_id != user.pk:
        raise RuleError("Only the report's owner can archive or restore it.")
    if report.status == Status.SUBMITTED:
        raise RuleError("A submitted report can't be archived or restored while it awaits a decision.")
    return report


@transaction.atomic
def archive_report(report, user):
    report = _lock_for_archiving(report, user)
    if report.archived_at:
        raise RuleError("This report is already archived.")
    report.archived_at = timezone.now()
    report.save(update_fields=["archived_at", "updated_at"])
    ReportEvent.objects.create(report=report, actor=user, action=Action.ARCHIVE)


@transaction.atomic
def restore_report(report, user):
    report = _lock_for_archiving(report, user)
    if not report.archived_at:
        raise RuleError("This report isn't archived.")
    report.archived_at = None
    report.save(update_fields=["archived_at", "updated_at"])
    ReportEvent.objects.create(report=report, actor=user, action=Action.RESTORE)
