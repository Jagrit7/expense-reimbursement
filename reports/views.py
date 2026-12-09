from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import services
from .forms import ApproversForm, LineForm, ReportForm
from .models import ExpenseLine
from .services import RuleError


@login_required
def home(request):
    return render(request, "home.html")


def get_report(request, pk):
    return get_object_or_404(services.visible_reports(request.user), pk=pk)


@login_required
def report_list(request):
    show_archived = request.GET.get("archived") == "1"
    reports = request.user.owned_reports.filter(archived_at__isnull=not show_archived).order_by("-created_at")
    return render(request, "reports/report_list.html", {"reports": reports, "show_archived": show_archived})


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
    approvers = report.approvers.order_by("full_name")
    context = {
        "report": report,
        "is_owner": report.owner_id == request.user.pk,
        "lines": report.lines.order_by("date", "pk"),
        "line_form": line_form,
        "approvers": approvers,
        "approvers_form": ApproversForm(owner=report.owner, initial={"approvers": approvers}),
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
