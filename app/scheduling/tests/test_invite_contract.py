from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .helpers import make_company, make_contract, make_staff


@patch("app.tasks.send_html_email.delay")
class InviteNeedsContractTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.today = timezone.localdate(timezone=self.company.tz)
        self.anna = make_staff(
            self.company, "Anna", email="anna@example.com")
        self.url = reverse("scheduling:staff-invite", args=[self.anna.pk])
        self.list = reverse("scheduling:staff-list")
        self.client.force_login(self.owner)

    def test_without_contract_no_invite(self, send):
        self.assertContains(self.client.get(self.list),
                            "crea prima il contratto")
        self.assertNotContains(self.client.get(self.list), self.url)
        page = self.client.post(self.url, follow=True)
        self.assertContains(page, "poi invia l&#x27;invito")
        send.assert_not_called()
        self.anna.refresh_from_db()
        self.assertIsNone(self.anna.user_id)

    def test_expired_contract_is_not_enough(self, send):
        make_contract(self.company, self.anna, 40,
                      end=self.today - timedelta(days=1))
        self.client.post(self.url)
        send.assert_not_called()

    def test_current_or_future_contract_is_enough(self, send):
        make_contract(self.company, self.anna, 40,
                      start=self.today + timedelta(days=10))
        self.assertContains(self.client.get(self.list), self.url)
        self.client.post(self.url)
        send.assert_called_once()


class EmployeePageWithoutContractTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.today = timezone.localdate(timezone=self.company.tz)
        self.anna = make_staff(self.company, "Anna")
        self.anna.user = get_user_model().objects.create_user(
            email="anna@example.com", password="pass12345", is_active=True)
        self.anna.save()
        self.client.force_login(self.anna.user)
        self.me = reverse("scheduling:me")

    def test_no_contract_shows_a_message(self):
        self.assertContains(self.client.get(self.me),
                            "Nessun contratto valido")

    def test_weeks_outside_the_contract_open(self):
        make_contract(self.company, self.anna, 40, start=self.today,
                      end=self.today + timedelta(days=30))
        self.assertNotContains(self.client.get(self.me),
                               "Nessun contratto valido")
        for days in (-60, 90):
            week = (self.today + timedelta(days=days)).isoformat()
            self.assertContains(self.client.get(self.me, {"week": week}),
                                "Nessun contratto valido")

    def test_owner_grid_still_hides_people_without_contract(self):
        from scheduling import services
        grid = services.week_grid(
            self.company, services.monday_of(self.today))
        self.assertEqual(grid["rows"], [])


class ProfileNeedsLoginTests(TestCase):
    def test_anonymous_goes_to_login(self):
        response = self.client.get(reverse("smd-dash:profile-view"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)
