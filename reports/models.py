from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse


class Status(models.TextChoices):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    PAID = "paid"


class Category(models.TextChoices):
    TRAVEL = "travel"
    MEALS = "meals"
    LODGING = "lodging"
    SUPPLIES = "supplies"
    TRANSPORT = "transport"
    OTHER = "other"


class Action(models.TextChoices):
    SUBMIT = "submit"
    APPROVE = "approve"
    REJECT = "reject"
    MARK_PAID = "mark_paid"
    ARCHIVE = "archive"
    RESTORE = "restore"
    COMMENT = "comment"


class Report(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_reports")
    title = models.CharField(max_length=200)
    period_start = models.DateField()
    period_end = models.DateField()
    status = models.CharField(max_length=16, choices=Status, default=Status.DRAFT)
    total_cents = models.BigIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approvers = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="ReportApprover", related_name="assigned_reports"
    )

    class Meta:
        db_table = "reports"
        constraints = [
            models.CheckConstraint(condition=Q(period_end__gte=F("period_start")), name="reports_period_valid"),
            models.CheckConstraint(condition=Q(status__in=Status.values), name="reports_status_valid"),
            models.CheckConstraint(condition=Q(total_cents__gte=0), name="reports_total_non_negative"),
        ]
        indexes = [
            models.Index(fields=["status", "submitted_at"], name="reports_status_submitted_idx"),
            models.Index(fields=["total_cents"], name="reports_total_idx"),
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("report_detail", args=[self.pk])


class ExpenseLine(models.Model):
    report = models.ForeignKey(Report, on_delete=models.PROTECT, related_name="lines")
    date = models.DateField()
    amount_cents = models.IntegerField()
    category = models.CharField(max_length=16, choices=Category)
    description = models.TextField()

    class Meta:
        db_table = "expense_lines"
        constraints = [
            models.CheckConstraint(condition=Q(amount_cents__gt=0), name="expense_lines_amount_positive"),
            models.CheckConstraint(condition=Q(category__in=Category.values), name="expense_lines_category_valid"),
        ]


class ReportApprover(models.Model):
    report = models.ForeignKey(Report, on_delete=models.PROTECT)
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "report_approvers"
        constraints = [
            models.UniqueConstraint(fields=["report", "approver"], name="report_approvers_unique"),
        ]


class ReportEvent(models.Model):
    report = models.ForeignKey(Report, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=16, choices=Action)
    from_status = models.CharField(max_length=16, choices=Status, null=True, blank=True)
    to_status = models.CharField(max_length=16, choices=Status, null=True, blank=True)
    body = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "report_events"
        constraints = [
            models.CheckConstraint(condition=Q(action__in=Action.values), name="report_events_action_valid"),
            models.CheckConstraint(
                condition=Q(from_status__isnull=True) | Q(from_status__in=Status.values),
                name="report_events_from_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(to_status__isnull=True) | Q(to_status__in=Status.values),
                name="report_events_to_status_valid",
            ),
            models.CheckConstraint(
                condition=~Q(action__in=[Action.REJECT, Action.COMMENT])
                | (Q(body__isnull=False) & ~Q(body__regex=r"^\s*$")),
                name="report_events_body_required",
            ),
            models.CheckConstraint(
                condition=Q(action__in=[Action.COMMENT, Action.ARCHIVE, Action.RESTORE])
                | Q(from_status__isnull=False, to_status__isnull=False),
                name="report_events_status_change_recorded",
            ),
        ]
        indexes = [
            models.Index(fields=["report", "created_at"], name="report_events_timeline_idx"),
            models.Index(fields=["action", "created_at"], name="report_events_action_idx"),
        ]


class AlertDismissal(models.Model):
    report = models.ForeignKey(Report, on_delete=models.PROTECT)
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    dismissed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "alert_dismissals"
        indexes = [
            models.Index(fields=["report", "approver", "dismissed_at"], name="alert_dismissals_lookup_idx"),
        ]
