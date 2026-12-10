import csv
import datetime
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, ProgrammingError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import Action, AlertDismissal, ExpenseLine, Report, ReportApprover, ReportEvent, Status
from . import services
from .dashboard import dashboard, start_of_week
from .services import RuleError, transition


class DatabaseRuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )

    def add_line(self, **fields):
        values = {"date": datetime.date(2026, 1, 2), "amount_cents": 1000, "category": "meals", "description": "Lunch"}
        return ExpenseLine.objects.create(report=self.report, **(values | fields))

    def add_event(self, **fields):
        return ReportEvent.objects.create(report=self.report, actor=self.approver, **fields)

    def test_event_cannot_be_updated(self):
        event = self.add_event(action="comment", body="Looks fine")
        with self.assertRaises(ProgrammingError), transaction.atomic():
            ReportEvent.objects.filter(pk=event.pk).update(body="Edited")

    def test_event_cannot_be_deleted(self):
        event = self.add_event(action="comment", body="Looks fine")
        with self.assertRaises(ProgrammingError), transaction.atomic():
            event.delete()

    def test_reject_and_comment_need_a_body(self):
        for action in ["reject", "comment"]:
            for body in [None, "", "   \n"]:
                with self.subTest(action=action, body=body), self.assertRaises(IntegrityError), transaction.atomic():
                    self.add_event(action=action, from_status="submitted", to_status="draft", body=body)

    def test_status_change_records_both_statuses(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add_event(action="approve", from_status="submitted")

    def test_invalid_choice_values_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.filter(pk=self.report.pk).update(status="rejected")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add_line(category="jewellery")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add_event(action="delete")

    def test_amount_must_be_positive(self):
        for amount in [0, -100]:
            with self.subTest(amount=amount), self.assertRaises(IntegrityError), transaction.atomic():
                self.add_line(amount_cents=amount)

    def test_period_end_not_before_start(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.filter(pk=self.report.pk).update(period_end=datetime.date(2025, 12, 31))

    def test_approver_assigned_once(self):
        ReportApprover.objects.create(report=self.report, approver=self.approver)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReportApprover.objects.create(report=self.report, approver=self.approver)



class OwnerViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.other = User.objects.create_user("other@example.com", "pw", full_name="Other")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )
        cls.line = ExpenseLine.objects.create(
            report=cls.report, date=datetime.date(2026, 1, 2), amount_cents=1000, category="meals", description="Lunch"
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def url(self, name, *args):
        return reverse(name, args=[self.report.pk, *args])

    def line_data(self, **fields):
        return {"date": "2026-01-03", "amount": "12.50", "category": "travel", "description": "Taxi"} | fields

    def set_status(self, status):
        Report.objects.filter(pk=self.report.pk).update(status=status)

    def total(self):
        self.report.refresh_from_db()
        return self.report.total_cents

    def test_other_user_gets_404(self):
        self.client.force_login(self.other)
        for name, args in [("report_detail", []), ("report_edit", []), ("line_edit", [self.line.pk])]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name, *args)).status_code, 404)
        for name, args in [("line_add", []), ("line_delete", [self.line.pk]), ("report_archive", [])]:
            with self.subTest(name=name):
                self.assertEqual(self.client.post(self.url(name, *args), self.line_data()).status_code, 404)
        self.assertEqual(list(self.report.lines.all()), [self.line])

    def test_create_report_checks_period(self):
        data = {"title": "Conference", "period_start": "2026-02-05", "period_end": "2026-02-01"}
        response = self.client.post(reverse("report_create"), data)
        self.assertContains(response, "The end date can&#x27;t be before the start date.")
        response = self.client.post(reverse("report_create"), data | {"period_end": "2026-02-07"})
        report = Report.objects.get(title="Conference")
        self.assertRedirects(response, report.get_absolute_url())
        self.assertEqual(report.owner, self.owner)

    def test_lines_change_total(self):
        self.client.post(self.url("line_add"), self.line_data(total_cents="1"))
        self.assertEqual(self.total(), 2250)
        self.client.post(self.url("line_edit", self.line.pk), self.line_data(amount="20"))
        self.assertEqual(self.total(), 3250)
        self.client.post(self.url("line_delete", self.line.pk))
        self.assertEqual(self.total(), 1250)

    def test_posted_total_is_ignored_on_report_edit(self):
        data = {"title": "Renamed", "period_start": "2026-01-01", "period_end": "2026-01-05", "total_cents": "99"}
        self.client.post(self.url("report_edit"), data)
        self.report.refresh_from_db()
        self.assertEqual((self.report.title, self.report.total_cents), ("Renamed", 0))

    def test_nothing_changes_unless_draft(self):
        self.set_status("submitted")
        self.client.post(self.url("report_edit"), {"title": "Renamed", "period_start": "2026-01-01", "period_end": "2026-01-05"})
        self.client.post(self.url("line_add"), self.line_data())
        self.client.post(self.url("line_edit", self.line.pk), self.line_data(amount="20"))
        response = self.client.post(self.url("line_delete", self.line.pk), follow=True)
        self.assertContains(response, "only be changed while it is a draft")
        self.report.refresh_from_db()
        self.assertEqual(self.report.title, "Trip")
        self.assertEqual(list(self.report.lines.values_list("amount_cents", flat=True)), [1000])

    def test_amount_parsing(self):
        self.client.post(self.url("line_add"), self.line_data(amount="12.50"))
        self.assertTrue(self.report.lines.filter(amount_cents=1250).exists())
        for amount in ["0", "-5", "1.005"]:
            with self.subTest(amount=amount):
                response = self.client.post(self.url("line_add"), self.line_data(amount=amount))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["line_form"].errors["amount"])
        self.assertEqual(self.report.lines.count(), 2)


class ArchiveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_archive_and_restore_write_events(self):
        self.client.post(reverse("report_archive", args=[self.report.pk]))
        self.assertNotContains(self.client.get(reverse("report_list")), "Trip")
        self.assertContains(self.client.get(reverse("report_list") + "?archived=1"), "Trip")
        self.client.post(reverse("report_restore", args=[self.report.pk]))
        self.assertContains(self.client.get(reverse("report_list")), "Trip")
        actions = list(self.report.events.order_by("pk").values_list("action", "actor", "to_status"))
        self.assertEqual(actions, [("archive", self.owner.pk, None), ("restore", self.owner.pk, None)])

    def test_refused_while_submitted(self):
        Report.objects.filter(pk=self.report.pk).update(status="submitted")
        response = self.client.post(reverse("report_archive", args=[self.report.pk]), follow=True)
        self.assertContains(response, "can&#x27;t be archived")
        self.report.refresh_from_db()
        self.assertIsNone(self.report.archived_at)
        self.assertFalse(self.report.events.exists())


class TransitionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.other_approver = User.objects.create_user("other@example.com", "pw", full_name="Other", role="approver")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )
        ExpenseLine.objects.create(
            report=cls.report, date=datetime.date(2026, 1, 2), amount_cents=1000, category="meals", description="Lunch"
        )
        ReportApprover.objects.create(report=cls.report, approver=cls.approver)

    def set_status(self, status):
        Report.objects.filter(pk=self.report.pk).update(status=status)

    def assertRefused(self, code, action, user, reason=None):
        status = Report.objects.get(pk=self.report.pk).status
        with self.assertRaises(RuleError) as caught:
            transition(self.report, action, user, reason)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(Report.objects.get(pk=self.report.pk).status, status)
        self.assertFalse(self.report.events.exists())

    def test_allowed_moves_write_events(self):
        transition(self.report, "submit", self.owner)
        transition(self.report, "reject", self.approver, "Missing receipt")
        transition(self.report, "submit", self.owner)
        transition(self.report, "approve", self.approver)
        report = transition(self.report, "mark_paid", self.other_approver)
        self.assertEqual(report.status, "paid")
        events = list(self.report.events.order_by("pk").values_list("action", "from_status", "to_status", "actor", "body"))
        self.assertEqual(events, [
            ("submit", "draft", "submitted", self.owner.pk, None),
            ("reject", "submitted", "draft", self.approver.pk, "Missing receipt"),
            ("submit", "draft", "submitted", self.owner.pk, None),
            ("approve", "submitted", "approved", self.approver.pk, None),
            ("mark_paid", "approved", "paid", self.other_approver.pk, None),
        ])

    def test_resubmit_updates_submitted_at(self):
        first = transition(self.report, "submit", self.owner).submitted_at
        transition(self.report, "reject", self.approver, "Wrong dates")
        second = transition(self.report, "submit", self.owner).submitted_at
        self.assertGreater(second, first)

    def test_approver_cannot_act_on_own_report(self):
        self.report.owner = self.approver
        self.report.save()
        for status, action in [("submitted", "approve"), ("submitted", "reject"), ("approved", "mark_paid")]:
            with self.subTest(action=action):
                self.set_status(status)
                self.assertRefused("own_report", action, self.approver, "No")

    def test_unassigned_approver_cannot_decide(self):
        self.set_status("submitted")
        self.assertRefused("not_assigned", "approve", self.other_approver)
        self.assertRefused("not_assigned", "reject", self.other_approver, "No")

    def test_employee_cannot_decide_or_pay(self):
        employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")
        ReportApprover.objects.create(report=self.report, approver=employee)
        self.set_status("submitted")
        self.assertRefused("not_approver", "approve", employee)
        self.set_status("approved")
        self.assertRefused("not_approver", "mark_paid", employee)

    def test_only_owner_submits(self):
        self.assertRefused("not_owner", "submit", self.approver)

    def test_reject_needs_reason(self):
        self.set_status("submitted")
        for reason in [None, "", "  \n"]:
            with self.subTest(reason=reason):
                self.assertRefused("reason_required", "reject", self.approver, reason)

    def test_illegal_moves(self):
        self.assertRefused("wrong_status", "approve", self.approver)
        self.set_status("approved")
        self.assertRefused("wrong_status", "reject", self.approver, "No")
        self.set_status("submitted")
        self.assertRefused("wrong_status", "submit", self.owner)
        self.set_status("paid")
        for action in ["submit", "approve", "reject", "mark_paid"]:
            with self.subTest(action=action):
                self.assertRefused("wrong_status", action, self.owner if action == "submit" else self.approver, "No")

    def test_wrong_status_message_explains(self):
        with self.assertRaisesMessage(RuleError, "Only submitted reports can be approved — this one is draft."):
            transition(self.report, "approve", self.approver)

    def test_submit_preconditions(self):
        self.report.lines.all().delete()
        self.assertRefused("no_lines", "submit", self.owner)
        ExpenseLine.objects.create(
            report=self.report, date=datetime.date(2026, 1, 2), amount_cents=1000, category="meals", description="Lunch"
        )
        self.report.approvers.clear()
        self.assertRefused("no_approvers", "submit", self.owner)
        Report.objects.filter(pk=self.report.pk).update(archived_at=timezone.now())
        self.assertRefused("archived", "submit", self.owner)


class ApproverAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )
        cls.line = ExpenseLine.objects.create(
            report=cls.report, date=datetime.date(2026, 1, 2), amount_cents=1000, category="meals", description="Lunch"
        )

    def setUp(self):
        self.client.force_login(self.approver)

    def url(self, name, *args):
        return reverse(name, args=[self.report.pk, *args])

    def set_status(self, status):
        Report.objects.filter(pk=self.report.pk).update(status=status)

    def test_sees_others_reports_only_after_submit(self):
        self.assertEqual(self.client.get(self.url("report_detail")).status_code, 404)
        for status in ["submitted", "approved", "paid"]:
            with self.subTest(status=status):
                self.set_status(status)
                self.assertEqual(self.client.get(self.url("report_detail")).status_code, 200)

    def test_employee_cannot_see_others_submitted_report(self):
        self.set_status("submitted")
        self.client.force_login(User.objects.create_user("employee@example.com", "pw", full_name="Employee"))
        self.assertEqual(self.client.get(self.url("report_detail")).status_code, 404)

    def test_cannot_edit_others_visible_report(self):
        self.set_status("submitted")
        data = {"title": "Renamed", "period_start": "2026-01-01", "period_end": "2026-01-05"}
        response = self.client.post(self.url("report_edit"), data, follow=True)
        self.assertContains(response, "Only the report&#x27;s owner can change it.")
        line_data = {"date": "2026-01-03", "amount": "99", "category": "travel", "description": "Taxi"}
        self.client.post(self.url("line_add"), line_data)
        self.client.post(self.url("line_edit", self.line.pk), line_data)
        self.client.post(self.url("line_delete", self.line.pk))
        self.client.post(self.url("report_archive"))
        self.report.refresh_from_db()
        self.assertEqual((self.report.title, self.report.total_cents, self.report.archived_at), ("Trip", 0, None))
        self.assertEqual(list(self.report.lines.values_list("amount_cents", flat=True)), [1000])

    def test_owner_check_does_not_rely_on_status(self):
        with self.assertRaises(RuleError) as caught:
            services.delete_line(self.line, self.approver)
        self.assertEqual(caught.exception.code, "not_owner")
        self.assertTrue(ExpenseLine.objects.filter(pk=self.line.pk).exists())


class AssignApproverTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner", role="approver")
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def assign(self, *users):
        return self.client.post(
            reverse("report_approvers", args=[self.report.pk]), {"approvers": [user.pk for user in users]}, follow=True
        )

    def test_owner_assigns_and_unassigns(self):
        self.assign(self.approver)
        self.assertEqual(list(self.report.approvers.all()), [self.approver])
        self.assign()
        self.assertFalse(self.report.approvers.exists())

    def test_only_other_approvers_can_be_chosen(self):
        for user in [self.owner, self.employee]:
            with self.subTest(user=user):
                self.assertContains(self.assign(user), "Choose approvers from the list.")
        self.assertFalse(self.report.approvers.exists())
        with self.assertRaises(RuleError) as caught:
            services.set_approvers(self.report, self.owner, [self.owner])
        self.assertEqual(caught.exception.code, "invalid_approver")

    def test_only_while_draft(self):
        Report.objects.filter(pk=self.report.pk).update(status="submitted")
        self.assertContains(self.assign(self.approver), "only be changed while it is a draft")
        self.assertFalse(self.report.approvers.exists())


class WorkflowViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com", "pw", full_name="Owner")
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.report = Report.objects.create(
            owner=cls.owner, title="Trip", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )
        ExpenseLine.objects.create(
            report=cls.report, date=datetime.date(2026, 1, 2), amount_cents=1000, category="meals", description="Lunch"
        )
        ReportApprover.objects.create(report=cls.report, approver=cls.approver)

    def post(self, user, name, data):
        self.client.force_login(user)
        return self.client.post(reverse(name, args=[self.report.pk]), data, follow=True)

    def test_reject_then_edit_and_resubmit(self):
        self.post(self.owner, "report_transition", {"action": "submit"})
        response = self.post(self.approver, "report_transition", {"action": "reject", "reason": "Missing receipt"})
        self.assertRedirects(response, reverse("approval_queue"))  # back in Draft, so hidden from the approver again
        self.assertContains(response, "Rejected “Trip”. It is back with Owner as a draft.")
        self.client.force_login(self.owner)
        response = self.client.get(self.report.get_absolute_url())
        self.assertContains(response, "Missing receipt")
        self.assertContains(response, "Submitted → Draft")
        self.post(self.owner, "report_edit", {"title": "Trip v2", "period_start": "2026-01-01", "period_end": "2026-01-05"})
        self.post(self.owner, "report_transition", {"action": "submit"})
        self.report.refresh_from_db()
        self.assertEqual((self.report.title, self.report.status), ("Trip v2", "submitted"))

    def test_refusal_is_shown(self):
        response = self.post(self.approver, "report_transition", {"action": "approve"})
        self.assertEqual(response.status_code, 404)
        Report.objects.filter(pk=self.report.pk).update(status="approved")
        response = self.post(self.approver, "report_transition", {"action": "reject", "reason": "No"})
        self.assertContains(response, "Only submitted reports can be rejected — this one is approved.")

    def test_owner_and_visible_approver_can_comment(self):
        self.post(self.owner, "report_comment", {"body": "Receipts attached"})
        Report.objects.filter(pk=self.report.pk).update(status="submitted")
        response = self.post(self.approver, "report_comment", {"body": "Thanks"})
        self.assertContains(response, "Receipts attached")
        self.assertContains(response, "Thanks")
        self.assertEqual(self.report.events.filter(action="comment").count(), 2)

    def test_comment_refused_when_blank_or_not_visible(self):
        response = self.post(self.owner, "report_comment", {"body": "   "})
        self.assertContains(response, "A comment can&#x27;t be empty.")
        self.assertEqual(self.post(self.approver, "report_comment", {"body": "Hi"}).status_code, 404)
        with self.assertRaises(RuleError) as caught:
            services.add_comment(self.report, self.approver, "Hi")
        self.assertEqual(caught.exception.code, "not_visible")
        self.assertFalse(self.report.events.exists())


class QueueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")
        dates = {"period_start": datetime.date(2026, 1, 1), "period_end": datetime.date(2026, 1, 5)}
        cls.assigned = Report.objects.create(owner=cls.employee, title="Assigned trip", status="submitted", **dates)
        ReportApprover.objects.create(report=cls.assigned, approver=cls.approver)
        Report.objects.create(owner=cls.employee, title="Other trip", status="submitted", **dates)
        Report.objects.create(owner=cls.approver, title="My own trip", status="submitted", **dates)
        Report.objects.create(owner=cls.employee, title="Draft trip", **dates)

    def test_queue_shows_all_submitted_and_marks_own(self):
        self.client.force_login(self.approver)
        response = self.client.get(reverse("approval_queue"))
        self.assertEqual([r.title for r in response.context["reports"]], ["Assigned trip", "Other trip", "My own trip"])
        self.assertContains(response, "Your report: another approver decides", count=1)

    def test_assigned_shows_only_mine(self):
        self.client.force_login(self.approver)
        response = self.client.get(reverse("assigned_to_me"))
        self.assertEqual(list(response.context["reports"]), [self.assigned])

    def test_employees_get_403(self):
        self.client.force_login(self.employee)
        for name in ["approval_queue", "assigned_to_me"]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), "Approval queue")


class ReportListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.second = User.objects.create_user("second@example.com", "pw", full_name="Second", role="approver")
        cls.alice = User.objects.create_user("alice@example.com", "pw", full_name="Alice")
        cls.bob = User.objects.create_user("bob@example.com", "pw", full_name="Bob")
        dates = {"period_start": datetime.date(2026, 1, 1), "period_end": datetime.date(2026, 1, 5)}
        submitted = timezone.now()

        def report(owner, title, status, total, days_ago=None):
            submitted_at = submitted - datetime.timedelta(days=days_ago) if days_ago is not None else None
            return Report.objects.create(
                owner=owner, title=title, status=status, total_cents=total, submitted_at=submitted_at, **dates
            )

        cls.paid = report(cls.alice, "Berlin trip", "paid", 500, days_ago=9)
        cls.submitted = report(cls.alice, "Client lunch", "submitted", 3000, days_ago=1)
        cls.approved = report(cls.bob, "BERLIN conference", "approved", 2000, days_ago=5)
        cls.draft = report(cls.bob, "Bob draft", "draft", 100)
        ReportApprover.objects.create(report=cls.submitted, approver=cls.approver)
        ReportApprover.objects.create(report=cls.submitted, approver=cls.second)
        ReportApprover.objects.create(report=cls.approved, approver=cls.second)

    def setUp(self):
        self.client.force_login(self.approver)

    def titles(self, **params):
        response = self.client.get(reverse("report_list"), params)
        self.assertEqual(response.status_code, 200)
        return [report.title for report in response.context["page"]]

    def test_approver_sees_others_submitted_newest_first(self):
        self.assertEqual(self.titles(), ["Client lunch", "BERLIN conference", "Berlin trip"])

    def test_employee_sees_only_own_reports(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.titles(), ["BERLIN conference", "Bob draft"])
        self.assertEqual(self.titles(owner=self.alice.pk), ["BERLIN conference", "Bob draft"])
        self.assertNotIn("owner", self.client.get(reverse("report_list")).context["form"].fields)

    def test_owner_filter_never_shows_others_drafts(self):
        self.assertEqual(self.titles(owner=self.bob.pk), ["BERLIN conference"])

    def test_search_is_case_insensitive(self):
        self.assertEqual(self.titles(q="berlin"), ["BERLIN conference", "Berlin trip"])

    def test_filters(self):
        self.assertEqual(self.titles(status="approved"), ["BERLIN conference"])
        self.assertEqual(self.titles(owner=self.alice.pk), ["Client lunch", "Berlin trip"])
        self.assertEqual(self.titles(approver=self.approver.pk), ["Client lunch"])

    def test_approver_filter_does_not_duplicate_rows(self):
        self.assertEqual(self.titles(approver=self.second.pk), ["Client lunch", "BERLIN conference"])

    def test_archived_hidden_by_default(self):
        Report.objects.filter(pk=self.paid.pk).update(archived_at=timezone.now())
        self.assertNotIn("Berlin trip", self.titles())
        self.assertEqual(self.titles(archived="1"), ["Berlin trip"])

    def test_sorts(self):
        self.assertEqual(self.titles(sort="submitted"), ["Berlin trip", "BERLIN conference", "Client lunch"])
        self.assertEqual(self.titles(sort="-total"), ["Client lunch", "BERLIN conference", "Berlin trip"])
        self.assertEqual(self.titles(sort="total"), ["Berlin trip", "BERLIN conference", "Client lunch"])

    def test_status_sorts_in_lifecycle_order(self):
        Report.objects.create(
            owner=self.approver, title="My draft", period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5)
        )
        lifecycle = ["My draft", "Client lunch", "BERLIN conference", "Berlin trip"]
        self.assertEqual(self.titles(sort="status"), lifecycle)
        self.assertEqual(self.titles(sort="-status"), lifecycle[::-1])

    def test_bad_values_are_ignored(self):
        expected = self.titles()
        for params in [{"sort": "owner__password"}, {"status": "lost"}, {"owner": "x"}, {"approver": "999999"}]:
            with self.subTest(params=params):
                self.assertEqual(self.titles(**params), expected)

    def test_pagination_counts_all_matches_and_keeps_filters(self):
        dates = {"period_start": datetime.date(2026, 1, 1), "period_end": datetime.date(2026, 1, 5)}
        for number in range(25):
            Report.objects.create(owner=self.approver, title=f"Taxi {number:02}", total_cents=number, **dates)
        response = self.client.get(reverse("report_list"), {"q": "taxi", "sort": "total"})
        self.assertContains(response, "25 matches")
        self.assertEqual(len(response.context["page"]), 20)
        self.assertContains(response, 'href="?q=taxi&amp;sort=total&amp;page=2"')
        self.assertEqual(self.titles(q="taxi", sort="total", page=2), [f"Taxi {number}" for number in range(20, 25)])

    def test_bad_page_falls_back(self):
        self.assertEqual(self.titles(page="x"), self.titles())
        self.assertEqual(self.titles(page="999"), self.titles())


class BulkTransitionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")
        dates = {"period_start": datetime.date(2026, 1, 1), "period_end": datetime.date(2026, 1, 5)}
        cls.valid = Report.objects.create(owner=cls.employee, title="Valid", status="submitted", **dates)
        cls.own = Report.objects.create(owner=cls.approver, title="Own", status="submitted", **dates)
        cls.unassigned = Report.objects.create(owner=cls.employee, title="Unassigned", status="submitted", **dates)
        cls.approved = Report.objects.create(owner=cls.employee, title="Approved", status="approved", **dates)
        cls.draft = Report.objects.create(owner=cls.employee, title="Draft", **dates)
        for report in [cls.valid, cls.approved, cls.draft]:
            ReportApprover.objects.create(report=report, approver=cls.approver)

    def codes(self, results):
        return {pk: error.code if error else "ok" for pk, report, error in results}

    def test_each_report_is_decided_on_its_own(self):
        missing = self.draft.pk + 100
        ids = [self.valid.pk, self.own.pk, self.unassigned.pk, self.approved.pk, self.draft.pk, missing]
        results = services.bulk_transition(ids, "approve", self.approver)
        self.assertEqual(self.codes(results), {
            self.valid.pk: "ok",
            self.own.pk: "own_report",
            self.unassigned.pk: "not_assigned",
            self.approved.pk: "wrong_status",
            self.draft.pk: "not_found",
            missing: "not_found",
        })
        statuses = dict(Report.objects.values_list("title", "status"))
        self.assertEqual(statuses, {
            "Valid": "approved", "Own": "submitted", "Unassigned": "submitted", "Approved": "approved", "Draft": "draft",
        })
        self.assertEqual(list(ReportEvent.objects.values_list("report", "action")), [(self.valid.pk, "approve")])

    def test_bulk_reject_records_the_reason(self):
        results = services.bulk_transition([self.valid.pk], "reject", self.approver, "Missing receipts")
        self.assertEqual(self.codes(results), {self.valid.pk: "ok"})
        self.assertEqual(self.valid.events.get().body, "Missing receipts")

    def test_bulk_reject_needs_a_reason(self):
        results = services.bulk_transition([self.valid.pk], "reject", self.approver, "  ")
        self.assertEqual(self.codes(results), {self.valid.pk: "reason_required"})
        self.assertFalse(ReportEvent.objects.exists())

    def test_result_page_names_own_reports_separately(self):
        self.client.force_login(self.approver)
        ids = [self.valid.pk, self.own.pk, self.approved.pk]
        response = self.client.post(reverse("bulk_transition"), {"action": "approve", "reports": ids})
        self.assertEqual([r.title for r in response.context["succeeded"]], ["Valid"])
        self.assertEqual([r.title for r in response.context["own"]], ["Own"])
        self.assertContains(response, "Refused because you own the report (1)")
        self.assertContains(response, "Only submitted reports can be approved — this one is approved.")

    def test_employees_get_403(self):
        self.client.force_login(self.employee)
        response = self.client.post(reverse("bulk_transition"), {"action": "approve", "reports": [self.valid.pk]})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(ReportEvent.objects.exists())


class ReimbursementsCsvTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="@Employee")
        dates = {"period_start": datetime.date(2026, 1, 1), "period_end": datetime.date(2026, 1, 5)}
        for title, cents in [("=SUM(A1)", 1250), ("Archived trip", 99999)]:
            report = Report.objects.create(owner=cls.employee, title=title, status="submitted", total_cents=cents, **dates)
            ReportApprover.objects.create(report=report, approver=cls.approver)
            transition(report, "approve", cls.approver)
        Report.objects.filter(title="Archived trip").update(archived_at=timezone.now())
        Report.objects.create(owner=cls.employee, title="Paid trip", status="paid", **dates)
        Report.objects.create(owner=cls.employee, title="Waiting trip", status="submitted", **dates)

    def test_lists_approved_reports_with_escaped_cells(self):
        self.client.force_login(self.approver)
        response = self.client.get(reverse("reimbursements_csv"))
        self.assertIn("attachment;", response["Content-Disposition"])
        rows = list(csv.reader(response.content.decode().splitlines()))
        self.assertEqual(rows[0], ["Report ID", "Title", "Owner", "Owner email", "Approved at", "Total"])
        self.assertEqual(
            [(title, owner, email, total) for _, title, owner, email, _, total in rows[1:]],
            [
                ("'=SUM(A1)", "'@Employee", "employee@example.com", "12.50"),
                ("Archived trip", "'@Employee", "employee@example.com", "999.99"),
            ],
        )
        approved_at = ReportEvent.objects.filter(action="approve").order_by("pk").first().created_at
        self.assertEqual(rows[1][4], approved_at.isoformat(timespec="seconds"))

    def test_employees_get_403(self):
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(reverse("reimbursements_csv")).status_code, 403)


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")
        colleague = User.objects.create_user("colleague@example.com", "pw", full_name="Colleague", role="approver")
        now = timezone.now()
        cls.this_week = start_of_week(now)

        cls.add_report(cls.employee, "draft", 100, "meals")
        cls.add_report(cls.employee, "submitted", 200, "travel")
        approved = cls.add_report(cls.employee, "approved", 400, "travel", archived_at=now)
        cls.add_event(approved, "approve", now)
        paid = cls.add_report(cls.employee, "paid", 800, "lodging")
        cls.add_event(paid, "approve", cls.this_week - datetime.timedelta(seconds=1))
        cls.add_event(paid, "mark_paid", now)
        older = cls.add_report(cls.employee, "paid", 1600, "meals")
        cls.add_event(older, "mark_paid", cls.this_week - datetime.timedelta(weeks=3))
        too_old = cls.add_report(cls.employee, "paid", 3200, "other")
        cls.add_event(too_old, "mark_paid", cls.this_week - datetime.timedelta(weeks=8))
        cls.add_report(colleague, "draft", 6400, "meals")
        cls.add_report(colleague, "submitted", 12800, "meals")

    @classmethod
    def add_report(cls, owner, status, cents, category, **fields):
        report = Report.objects.create(
            owner=owner, title="Trip", status=status, total_cents=cents,
            period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5), **fields,
        )
        ExpenseLine.objects.create(
            report=report, date=datetime.date(2026, 1, 2), amount_cents=cents, category=category, description="Cost"
        )
        return report

    @classmethod
    def add_event(cls, report, action, when):
        from_status, to_status = {"approve": ("submitted", "approved"), "mark_paid": ("approved", "paid")}[action]
        with mock.patch("django.utils.timezone.now", return_value=when):
            ReportEvent.objects.create(
                report=report, actor=cls.approver, action=action, from_status=from_status, to_status=to_status
            )

    def test_employee_headline_numbers(self):
        data = dashboard(self.employee)
        self.assertEqual(data["awaiting_approval"], 1)
        self.assertEqual(data["reimbursements_due_cents"], 400)
        self.assertEqual(data["approved_this_week"], 1)
        self.assertEqual(data["paid_this_week"], 1)

    def test_employee_status_breakdown_has_only_own_reports(self):
        by_status = dashboard(self.employee)["by_status"]
        self.assertEqual(
            [(row["label"], row["count"], row["total_cents"]) for row in by_status.values()],
            [("Draft", 1, 100), ("Submitted", 1, 200), ("Approved", 1, 400), ("Paid", 3, 5600)],
        )

    def test_approver_sees_others_non_draft_reports(self):
        data = dashboard(self.approver)
        self.assertEqual(data["awaiting_approval"], 2)
        self.assertEqual(
            [(row["count"], row["total_cents"]) for row in data["by_status"].values()],
            [(0, 0), (2, 13000), (1, 400), (3, 5600)],
        )

    def test_category_breakdown(self):
        by_category = dashboard(self.employee)["by_category"]
        self.assertEqual(
            {category: (row["count"], row["total_cents"]) for category, row in by_category.items()},
            {
                "travel": (2, 600), "meals": (2, 1700), "lodging": (1, 800),
                "supplies": (0, 0), "transport": (0, 0), "other": (1, 3200),
            },
        )

    def test_paid_per_week_covers_eight_weeks(self):
        paid_per_week = dashboard(self.employee)["paid_per_week"]
        self.assertEqual(paid_per_week[0][0], (self.this_week - datetime.timedelta(weeks=7)).date())
        self.assertEqual([total for _, total in paid_per_week], [0, 0, 0, 0, 1600, 0, 0, 800])

    def test_home_shows_dashboard(self):
        self.client.force_login(self.employee)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Awaiting approval")
        self.assertContains(response, '<script id="paid-per-week" type="application/json">')


NOW = datetime.datetime(2026, 6, 15, 12, 0, tzinfo=datetime.timezone.utc)
DAY = datetime.timedelta(days=1)
SECOND = datetime.timedelta(seconds=1)


class AlertTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.approver = User.objects.create_user("approver@example.com", "pw", full_name="Approver", role="approver")
        cls.colleague = User.objects.create_user("colleague@example.com", "pw", full_name="Colleague", role="approver")
        cls.employee = User.objects.create_user("employee@example.com", "pw", full_name="Employee")

    def setUp(self):
        patcher = mock.patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add_report(self, waiting, status="submitted", assigned=True):
        report = Report.objects.create(
            owner=self.employee, title="Trip", status=status, submitted_at=NOW - waiting,
            period_start=datetime.date(2026, 1, 1), period_end=datetime.date(2026, 1, 5),
        )
        if assigned:
            report.approvers.set([self.approver, self.colleague])
        return report

    def dismiss(self, report, approver, age):
        with mock.patch("django.utils.timezone.now", return_value=NOW - age):
            AlertDismissal.objects.create(report=report, approver=approver)

    def test_alert_starts_just_after_stale_days(self):
        self.add_report(3 * DAY)
        stale = self.add_report(3 * DAY + SECOND)
        self.assertEqual(list(services.alerts(self.approver)), [stale])

    def test_unassigned_and_decided_reports_do_not_alert(self):
        self.add_report(5 * DAY, assigned=False)
        self.add_report(5 * DAY, status="approved")
        self.assertFalse(services.alerts(self.approver).exists())

    def test_dismissed_alert_returns_after_reappear_days(self):
        hidden = self.add_report(5 * DAY)
        self.dismiss(hidden, self.approver, 2 * DAY - SECOND)
        returned = self.add_report(5 * DAY)
        self.dismiss(returned, self.approver, 2 * DAY)
        self.assertEqual(list(services.alerts(self.approver)), [returned])

    @override_settings(ALERT_REAPPEAR_DAYS=10)
    def test_dismissal_before_resubmission_does_not_hide_alert(self):
        # The reappear period has to outlast the stale period for an older dismissal to still be recent.
        report = self.add_report(4 * DAY)
        self.dismiss(report, self.approver, 5 * DAY)
        self.assertEqual(list(services.alerts(self.approver)), [report])

    def test_dismissal_is_per_approver(self):
        report = self.add_report(5 * DAY)
        services.dismiss_alert(report, self.approver)
        self.assertFalse(services.alerts(self.approver).exists())
        self.assertEqual(list(services.alerts(self.colleague)), [report])
        self.assertEqual(AlertDismissal.objects.count(), 1)

    def test_dismiss_refused_when_not_assigned_or_not_alerting(self):
        for report, code in [
            (self.add_report(5 * DAY, assigned=False), "not_assigned"),
            (self.add_report(DAY), "no_alert"),
            (self.add_report(5 * DAY, status="approved"), "no_alert"),
        ]:
            with self.subTest(code=code):
                with self.assertRaises(RuleError) as caught:
                    services.dismiss_alert(report, self.approver)
                self.assertEqual(caught.exception.code, code)
        self.assertFalse(AlertDismissal.objects.exists())

    def test_alerts_page_and_badge(self):
        self.add_report(DAY)
        stale = [self.add_report(5 * DAY), self.add_report(4 * DAY)]
        self.client.force_login(self.approver)
        response = self.client.get(reverse("alert_list"))
        self.assertEqual(list(response.context["reports"]), stale)
        self.assertContains(response, '<span class="badge text-bg-danger">2</span>', html=True)

    def test_dismiss_from_alerts_page(self):
        report = self.add_report(5 * DAY)
        self.client.force_login(self.approver)
        response = self.client.post(reverse("alert_dismiss", args=[report.pk]), follow=True)
        self.assertRedirects(response, reverse("alert_list"))
        self.assertEqual(list(response.context["reports"]), [])

    def test_employee_gets_403_and_no_badge(self):
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(reverse("alert_list")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), reverse("alert_list"))


class SeedDemoTests(TestCase):
    def test_seed_covers_every_state_and_runs_once(self):
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(set(Report.objects.values_list("status", flat=True)), set(Status))
        self.assertTrue(Report.objects.filter(archived_at__isnull=False).exists())
        self.assertTrue(services.alerts(User.objects.get(email="approver@demo.com")).exists())

        counts = Report.objects.count(), ReportEvent.objects.count()
        output = StringIO()
        call_command("seed_demo", stdout=output)
        self.assertEqual((Report.objects.count(), ReportEvent.objects.count()), counts)
        self.assertIn("already exists", output.getvalue())

    def test_seed_timelines_are_backdated_in_order(self):
        call_command("seed_demo", stdout=StringIO())
        now = timezone.now()
        paid_weeks = {
            start_of_week(event.created_at) for event in ReportEvent.objects.filter(action=Action.MARK_PAID)
        }
        self.assertGreaterEqual(len(paid_weeks), 6)
        for report in Report.objects.all():
            times = [report.created_at, *report.events.order_by("pk").values_list("created_at", flat=True)]
            self.assertEqual(times, sorted(times))
            self.assertLess(times[-1], now)
