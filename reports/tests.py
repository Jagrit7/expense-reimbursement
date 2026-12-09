import datetime

from django.db import IntegrityError, ProgrammingError, transaction
from django.test import TestCase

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

