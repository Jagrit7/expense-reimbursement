from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncWeek
from django.utils import timezone

from .models import Action, Category, ExpenseLine, ReportEvent, Status
from .services import visible_reports


def start_of_week(moment):
    return moment.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=moment.weekday())


def _zero_filled(rows, field, choices):
    filled = {choice: {"label": choice.label, "count": 0, "total_cents": 0} for choice in choices}
    for row in rows:
        filled[row[field]].update(count=row["count"], total_cents=row["total_cents"])
    return filled


def dashboard(user):
    # Archived reports count everywhere: archiving only hides a report from its owner's list.
    reports = visible_reports(user)
    this_week = start_of_week(timezone.now())
    weeks = [this_week - timedelta(weeks=n) for n in range(7, -1, -1)]

    by_status = _zero_filled(
        reports.values("status").annotate(count=Count("pk"), total_cents=Sum("total_cents")), "status", Status
    )
    by_category = _zero_filled(
        ExpenseLine.objects.filter(report__in=reports)
        .values("category")
        .annotate(count=Count("pk"), total_cents=Sum("amount_cents")),
        "category",
        Category,
    )
    events = ReportEvent.objects.filter(report__in=reports)
    counts = events.filter(created_at__gte=this_week).aggregate(
        approved=Count("pk", filter=Q(action=Action.APPROVE)),
        paid=Count("pk", filter=Q(action=Action.MARK_PAID)),
    )
    paid_by_week = dict(
        events.filter(action=Action.MARK_PAID, created_at__gte=weeks[0])
        .annotate(week=TruncWeek("created_at"))
        .values("week")
        .annotate(total=Sum("report__total_cents"))
        .values_list("week", "total")
    )

    return {
        "awaiting_approval": by_status[Status.SUBMITTED]["count"],
        "reimbursements_due_cents": by_status[Status.APPROVED]["total_cents"],
        "approved_this_week": counts["approved"],
        "paid_this_week": counts["paid"],
        "by_status": by_status,
        "by_category": by_category,
        "paid_per_week": [(week.date(), paid_by_week.get(week, 0)) for week in weeks],
    }
