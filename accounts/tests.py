from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .models import User


class UserConstraintTests(TestCase):
    def test_email_unique_ignoring_case(self):
        User.objects.create_user("ann@example.com", "pw", full_name="Ann")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("ANN@example.com", "pw", full_name="Ann again")

    def test_invalid_role_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("bob@example.com", "pw", full_name="Bob", role="admin")


class LoginTests(TestCase):
    def test_home_requires_login(self):
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, f"{reverse('login')}?next=/")

    def test_login_with_any_email_case(self):
        User.objects.create_user("ann@example.com", "a-long-password", full_name="Ann")
        response = self.client.post(
            reverse("login"), {"username": "Ann@Example.com", "password": "a-long-password"}, follow=True
        )
        self.assertContains(response, "Ann (Employee)")
