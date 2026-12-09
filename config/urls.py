from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from reports import views

urlpatterns = [
    path("", views.home, name="home"),
    path("reports/", views.report_list, name="report_list"),
    path("queue/", views.approval_queue, name="approval_queue"),
    path("queue/assigned/", views.assigned_to_me, name="assigned_to_me"),
    path("queue/bulk/", views.bulk_transition, name="bulk_transition"),
    path("queue/reimbursements.csv", views.reimbursements_csv, name="reimbursements_csv"),
    path("alerts/", views.alert_list, name="alert_list"),
    path("alerts/<int:pk>/dismiss/", views.alert_dismiss, name="alert_dismiss"),
    path("reports/new/", views.report_create, name="report_create"),
    path("reports/<int:pk>/", views.report_detail, name="report_detail"),
    path("reports/<int:pk>/edit/", views.report_edit, name="report_edit"),
    path("reports/<int:pk>/archive/", views.report_archive, name="report_archive"),
    path("reports/<int:pk>/restore/", views.report_restore, name="report_restore"),
    path("reports/<int:pk>/transition/", views.report_transition, name="report_transition"),
    path("reports/<int:pk>/comment/", views.report_comment, name="report_comment"),
    path("reports/<int:pk>/approvers/", views.report_approvers, name="report_approvers"),
    path("reports/<int:pk>/lines/add/", views.line_add, name="line_add"),
    path("reports/<int:pk>/lines/<int:line_pk>/edit/", views.line_edit, name="line_edit"),
    path("reports/<int:pk>/lines/<int:line_pk>/delete/", views.line_delete, name="line_delete"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]
