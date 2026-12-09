from django.contrib import admin

from .models import AlertDismissal, ExpenseLine, Report, ReportApprover, ReportEvent


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "status", "total_cents", "submitted_at", "archived_at"]
    list_filter = ["status"]
    search_fields = ["title"]
    readonly_fields = ["total_cents"]


@admin.register(ExpenseLine)
class ExpenseLineAdmin(admin.ModelAdmin):
    list_display = ["report", "date", "category", "amount_cents"]

    # Lines change only through the app, which keeps the report total in step.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReportApprover)
class ReportApproverAdmin(admin.ModelAdmin):
    list_display = ["report", "approver", "assigned_at"]


@admin.register(ReportEvent)
class ReportEventAdmin(admin.ModelAdmin):
    list_display = ["report", "actor", "action", "from_status", "to_status", "created_at"]
    list_filter = ["action"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AlertDismissal)
class AlertDismissalAdmin(admin.ModelAdmin):
    list_display = ["report", "approver", "dismissed_at"]
