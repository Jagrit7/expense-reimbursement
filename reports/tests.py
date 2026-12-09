import datetime

from django.db import IntegrityError, ProgrammingError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from .models import ExpenseLine, Report, ReportApprover, ReportEvent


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
