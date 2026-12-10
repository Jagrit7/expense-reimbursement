import random
from collections import Counter
from datetime import timedelta
from unittest import mock

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Role, User
from reports import services
from reports.forms import LineForm, ReportForm
from reports.models import Action, Report, Status

PASSWORD = "demo1234"

PEOPLE = {
    "employee": ("employee@demo.com", "Priya Raman", Role.EMPLOYEE),
    "employee2": ("employee2@demo.com", "Daniel Okafor", Role.EMPLOYEE),
    "approver": ("approver@demo.com", "Laura Chen", Role.APPROVER),
    "approver2": ("approver2@demo.com", "Marcus Webb", Role.APPROVER),
    "approver3": ("approver3@demo.com", "Sofia Alvarez", Role.APPROVER),
}

# category, description, lowest and highest amount in dollars
EXPENSES = [
    ("travel", "Return flight, economy", 180, 650),
    ("travel", "Train ticket to client site", 40, 160),
    ("lodging", "Hotel, two nights", 220, 520),
    ("lodging", "Hotel, one night near the venue", 110, 260),
    ("meals", "Dinner with the client team", 60, 240),
    ("meals", "Team lunch", 30, 120),
    ("meals", "Breakfast while travelling", 8, 25),
    ("transport", "Taxi from the airport", 25, 70),
    ("transport", "Rental car, three days", 120, 300),
    ("transport", "Parking at the office garage", 10, 40),
    ("supplies", "Printer paper and toner", 35, 140),
    ("supplies", "USB-C adapters for the workshop", 20, 90),
    ("other", "Conference registration fee", 150, 600),
    ("other", "Visa processing fee", 60, 160),
]

# owner, title, days ago it was created, where it ends up, assigned approvers (the first one decides and pays)
REPORTS = [
    ("employee", "Q3 sales conference, Chicago", 54, "paid", ["approver", "approver2"]),
    ("employee", "Client workshop, Denver", 40, "paid", ["approver2", "approver"]),
    ("employee", "Team offsite supplies", 26, "paid", ["approver", "approver3"]),
    ("employee", "Customer visit, Austin", 12, "paid", ["approver3", "approver"]),
    ("employee", "Trade show booth, Las Vegas", 6, "approved", ["approver", "approver2"]),
    ("employee", "Partner dinner series", 9, "submitted", ["approver", "approver3"]),
    ("employee", "Regional training, Atlanta", 6, "submitted", ["approver", "approver2"]),
    ("employee", "Home office equipment", 8, "rejected", ["approver", "approver2"]),
    ("employee", "December client lunches", 3, "draft", ["approver"]),
    ("employee", "Upcoming trip, Seattle", 1, "empty", []),
    ("employee2", "Site survey, Phoenix", 47, "paid", ["approver", "approver3"]),
    ("employee2", "Recruiting fair, Boston", 33, "paid", ["approver2", "approver"]),
    ("employee2", "Vendor audit, Toronto", 19, "paid", ["approver", "approver2"]),
    ("employee2", "Hackathon catering", 5, "paid", ["approver3", "approver"]),
    ("employee2", "Field install, Portland", 4, "approved", ["approver2", "approver"]),
    ("employee2", "Conference travel, San Diego", 5, "submitted", ["approver", "approver2"]),
    ("employee2", "Software licences", 2, "submitted", ["approver", "approver3"]),
    ("employee2", "Taxi receipts, November", 10, "rejected", ["approver2", "approver"]),
    ("employee2", "Client pitch, New York", 2, "draft", ["approver", "approver2"]),
    ("approver", "Leadership summit, Washington", 5, "submitted", ["approver2", "approver3"]),
    ("approver", "Audit committee travel", 6, "approved", ["approver2", "approver3"]),
    ("approver2", "Board meeting, San Francisco", 30, "paid", ["approver", "approver3"]),
]

REJECT_REASONS = {
    "Home office equipment": "Monitors over $300 need a purchase order. Please take them out and resubmit.",
    "Taxi receipts, November": "Two of these taxis have no receipt attached.",
}

COMMENTS = {
    "Partner dinner series": [
        ("approver", "Can you attach the receipt for the second dinner?"),
        ("employee", "Added it to the shared drive. It was a table of six."),
    ],
    "Customer visit, Austin": [("approver3", "Thanks for keeping the hotel under the limit.")],
    "Field install, Portland": [("approver2", "Approved. Finance will pay this with the next run.")],
    "Leadership summit, Washington": [("approver2", "I'll look at this once the travel policy update is out.")],
}

ARCHIVED = {"Client workshop, Denver", "Taxi receipts, November"}


def at(moment):
    return mock.patch("django.utils.timezone.now", return_value=moment)


def valid(form):
    if not form.is_valid():
        raise CommandError(form.errors.as_text())
    return form


def add_lines(rng, report, user, start, end):
    for category, description, low, high in rng.sample(EXPENSES, rng.randint(1, 5)):
        form = LineForm({
            "date": start + timedelta(days=rng.randint(0, (end - start).days)),
            "amount": f"{rng.randint(low * 100, high * 100) / 100:.2f}",
            "category": category,
            "description": description,
        })
        services.save_line(report, valid(form), user)


def seed_report(rng, users, owner, title, days_ago, stage, approvers):
    owner = users[owner]
    approvers = [users[key] for key in approvers]
    today = timezone.now().replace(hour=9, minute=0, second=0, microsecond=0)
    created = today - timedelta(days=days_ago) + timedelta(minutes=rng.randint(0, 360))
    end = created.date() - timedelta(days=1)
    start = end - timedelta(days=rng.randint(2, 6))

    with at(created):
        form = valid(ReportForm({"title": title, "period_start": start, "period_end": end}))
        form.instance.owner = owner
        report = form.save()
        if stage != "empty":
            add_lines(rng, report, owner, start, end)
            services.set_approvers(report, owner, approvers)
    if stage in ("empty", "draft"):
        return

    submitted = created + timedelta(days=1)
    with at(submitted):
        services.transition(report, Action.SUBMIT, owner)
    for hours, (author, body) in enumerate(COMMENTS.get(title, []), start=2):
        with at(submitted + timedelta(hours=hours)):
            services.add_comment(report, users[author], body)

    decider = approvers[0]
    with at(created + timedelta(days=2)):
        if stage == "rejected":
            services.transition(report, Action.REJECT, decider, REJECT_REASONS[title])
        elif stage in ("approved", "paid"):
            services.transition(report, Action.APPROVE, decider)
    if stage == "paid":
        with at(created + timedelta(days=4)):
            services.transition(report, Action.MARK_PAID, decider)
    if title in ARCHIVED:
        with at(created + timedelta(days=5)):
            services.archive_report(report, owner)


class Command(BaseCommand):
    help = "Create demo users and reports in every state. Does nothing if the demo users already exist."

    def handle(self, *args, **options):
        if User.objects.filter(email__iexact=PEOPLE["employee"][0]).exists():
            self.stdout.write("Demo data already exists, nothing changed.")
            return

        rng = random.Random(11)
        with transaction.atomic():
            users = {
                key: User.objects.create_user(email, PASSWORD, full_name=name, role=role)
                for key, (email, name, role) in PEOPLE.items()
            }
            for report in REPORTS:
                seed_report(rng, users, *report)

        statuses = Counter(Report.objects.filter(owner__in=users.values()).values_list("status", flat=True))
        self.stdout.write("Created " + ", ".join(f"{statuses[status]} {status}" for status in Status) + " reports.")
        self.stdout.write(f"{len(ARCHIVED)} are archived.")
        self.stdout.write(f"Alerts for approver@demo.com: {services.alerts(users['approver']).count()}")
        self.stdout.write(f"Log in as any of these with the password {PASSWORD}:")
        for email, name, role in PEOPLE.values():
            self.stdout.write(f"  {email}  ({name}, {role})")
