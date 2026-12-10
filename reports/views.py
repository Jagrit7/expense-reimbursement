import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import services
from .dashboard import dashboard
from .forms import ApproversForm, LineForm, ReportFilterForm, ReportForm
from .models import Action, ExpenseLine, Report, Status
from .services import RuleError


@login_required
def home(request):
    return render(request, "home.html", dashboard(request.user))


def get_report(request, pk):
    return get_object_or_404(services.visible_reports(request.user), pk=pk)


@login_required
def report_list(request):
    form = ReportFilterForm(request.GET, user=request.user)
    page = Paginator(form.reports(), 20).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "reports/report_list.html", {"form": form, "page": page, "params": params.urlencode()})


@login_required
def approval_queue(request):
    return render_queue(request, "Approval queue", Report.objects.all())


@login_required
def assigned_to_me(request):
    return render_queue(request, "Assigned to me", request.user.assigned_reports.all())


def render_queue(request, title, reports):
    if not request.user.is_approver:
        raise PermissionDenied
    reports = reports.filter(status=Status.SUBMITTED).select_related("owner").order_by("submitted_at", "pk")
    return render(request, "reports/queue.html", {"title": title, "reports": reports})


@login_required
@require_POST
def bulk_transition(request):
    if not request.user.is_approver:
        raise PermissionDenied
    action = request.POST.get("action")
    if action not in (Action.APPROVE, Action.REJECT):
        return HttpResponseBadRequest()
    ids = list(dict.fromkeys(int(pk) for pk in request.POST.getlist("reports") if pk.isdecimal()))
    results = services.bulk_transition(ids, action, request.user, request.POST.get("reason"))
    context = {
        "action": action,
        "succeeded": [report for pk, report, error in results if not error],
        "own": [report for pk, report, error in results if error and error.code == "own_report"],
        "refused": [(pk, report, error) for pk, report, error in results if error and error.code != "own_report"],
    }
    return render(request, "reports/bulk_result.html", context)


@login_required
def alert_list(request):
    if not request.user.is_approver:
        raise PermissionDenied
    return render(request, "reports/alerts.html", {"reports": services.alerts(request.user)})


@login_required
@require_POST
def alert_dismiss(request, pk):
    try:
        services.dismiss_alert(get_report(request, pk), request.user)
    except RuleError as error:
        messages.error(request, error)
    return redirect("alert_list")


def csv_cell(value):
    value = str(value)
    # A spreadsheet would run a cell starting with one of these as a formula.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


@login_required
def reimbursements_csv(request):
    if not request.user.is_approver:
        raise PermissionDenied
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="reimbursements-due-{timezone.localdate()}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Report ID", "Title", "Owner", "Owner email", "Approved at", "Total"])
    for report in services.reimbursements_due():
        approved_at = report.approved_at.isoformat(timespec="seconds") if report.approved_at else ""
        row = [report.pk, report.title, report.owner.full_name, report.owner.email, approved_at]
        writer.writerow([csv_cell(value) for value in row] + [Decimal(report.total_cents).scaleb(-2)])
    return response


@login_required
def report_create(request):
    form = ReportForm(request.POST or None)
    if form.is_valid():
        form.instance.owner = request.user
        report = form.save()
        return redirect(report)
    return render(request, "reports/report_form.html", {"form": form})


@login_required
def report_edit(request, pk):
    report = get_report(request, pk)
    try:
        services.check_editable(report, request.user)
    except RuleError as error:
        messages.error(request, error)
        return redirect(report)
    form = ReportForm(request.POST or None, instance=report)
    if form.is_valid():
        try:
            services.update_report(form, request.user)
        except RuleError as error:
            messages.error(request, error)
        return redirect(report)
    return render(request, "reports/report_form.html", {"form": form, "report": report})


def render_detail(request, report, line_form):
    user = request.user
    is_owner = report.owner_id == user.pk
    approvers = report.approvers.order_by("full_name")
    # Buttons only; transition() makes the real checks.
    context = {
        "report": report,
        "is_owner": is_owner,
        "can_decide": report.status == Status.SUBMITTED and user.is_approver and not is_owner and user in approvers,
        "can_mark_paid": report.status == Status.APPROVED and user.is_approver and not is_owner,
        "lines": report.lines.order_by("date", "pk"),
        "line_form": line_form,
        "approvers": approvers,
        "approvers_form": ApproversForm(owner=report.owner, initial={"approvers": approvers}),
        "events": report.events.select_related("actor").order_by("created_at", "pk"),
    }
    return render(request, "reports/report_detail.html", context)


@login_required
def report_detail(request, pk):
    return render_detail(request, get_report(request, pk), LineForm())


@login_required
@require_POST
def report_archive(request, pk):
    report = get_report(request, pk)
    try:
        services.archive_report(report, request.user)
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)


@login_required
@require_POST
def report_restore(request, pk):
    report = get_report(request, pk)
    try:
        services.restore_report(report, request.user)
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)


@login_required
@require_POST
def report_transition(request, pk):
    report = get_report(request, pk)
    try:
        services.transition(report, request.POST.get("action"), request.user, request.POST.get("reason"))
    except RuleError as error:
        messages.error(request, error)
    else:
        if request.POST.get("action") == Action.REJECT:
            # The report is a draft again, which approvers can't see.
            messages.success(request, f"Rejected “{report.title}”. It is back with {report.owner.full_name} as a draft.")
            return redirect("approval_queue")
    return redirect(report)


@login_required
@require_POST
def report_comment(request, pk):
    report = get_report(request, pk)
    try:
        services.add_comment(report, request.user, request.POST.get("body", ""))
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)


@login_required
@require_POST
def report_approvers(request, pk):
    report = get_report(request, pk)
    form = ApproversForm(request.POST, owner=report.owner)
    if not form.is_valid():
        messages.error(request, "Choose approvers from the list.")
        return redirect(report)
    try:
        services.set_approvers(report, request.user, form.cleaned_data["approvers"])
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)


@login_required
@require_POST
def line_add(request, pk):
    report = get_report(request, pk)
    form = LineForm(request.POST)
    if not form.is_valid():
        return render_detail(request, report, form)
    try:
        services.save_line(report, form, request.user)
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)


@login_required
def line_edit(request, pk, line_pk):
    report = get_report(request, pk)
    line = get_object_or_404(ExpenseLine, pk=line_pk, report=report)
    try:
        services.check_editable(report, request.user)
    except RuleError as error:
        messages.error(request, error)
        return redirect(report)
    form = LineForm(request.POST or None, instance=line)
    if form.is_valid():
        try:
            services.save_line(report, form, request.user)
        except RuleError as error:
            messages.error(request, error)
        return redirect(report)
    return render(request, "reports/line_form.html", {"form": form, "report": report})


@login_required
@require_POST
def line_delete(request, pk, line_pk):
    report = get_report(request, pk)
    line = get_object_or_404(ExpenseLine, pk=line_pk, report=report)
    try:
        services.delete_line(line, request.user)
    except RuleError as error:
        messages.error(request, error)
    return redirect(report)
