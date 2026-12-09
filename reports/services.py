from django.db import transaction
from django.db.models import Sum

from .models import Report, Status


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

