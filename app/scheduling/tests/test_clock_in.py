"""Timbrature: ossatura (interruttore e regole di piano)."""
from django.test import TestCase
from django.urls import reverse

from scheduling import plans

from .helpers import make_company


def settings_data(**extra):
    data = {"name": "Azienda", "rest_check": "on", "rest_daily_hours": 11,
            "rest_weekly_hours": 35, "stats_sunday_streak": 3,
            "stats_days_in_row": 7, "stats_overtime_week": "4.0",
            "stats_absence_min": 3, "stats_absence_times": "2.0"}
    data.update(extra)
    return data


class ClockInPlanTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()

    def test_off_by_default_on_every_plan(self):
        for plan in ("free", "pro", "business"):
            self.company.plan = plan
            self.assertFalse(plans.clock_in_active(self.company), plan)

    def test_included_in_pro_and_business_but_must_be_switched_on(self):
        self.company.clock_in_enabled = True
        for plan, expected in (("free", False), ("pro", True),
                               ("business", True)):
            self.company.plan = plan
            self.assertEqual(plans.clock_in_active(self.company), expected)

    def test_free_plan_can_buy_it_as_an_extra(self):
        self.company.clock_in_enabled = True
        self.company.clock_in_extra = True
        self.assertTrue(plans.clock_in_active(self.company))

    def test_extra_alone_does_not_switch_it_on(self):
        self.company.clock_in_extra = True
        self.assertFalse(plans.clock_in_active(self.company))


class ClockInSettingsTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company(plan="pro")
        self.client.force_login(self.user)

    def save(self, **extra):
        return self.client.post(reverse("scheduling:settings"),
                                settings_data(**extra), follow=True)

    def test_owner_switches_it_on_and_off(self):
        self.save(clock_in_enabled="on")
        self.company.refresh_from_db()
        self.assertTrue(self.company.clock_in_enabled)
        self.save()
        self.company.refresh_from_db()
        self.assertFalse(self.company.clock_in_enabled)

    def test_free_plan_cannot_switch_it_on(self):
        self.company.plan = "free"
        self.company.save()
        resp = self.save(clock_in_enabled="on")
        self.assertContains(resp, "Pro e Business")
        self.company.refresh_from_db()
        self.assertFalse(self.company.clock_in_enabled)

    def test_free_plan_with_the_extra_can_switch_it_on(self):
        self.company.plan = "free"
        self.company.clock_in_extra = True
        self.company.save()
        self.save(clock_in_enabled="on")
        self.company.refresh_from_db()
        self.assertTrue(self.company.clock_in_enabled)

    def test_settings_page_explains_the_service(self):
        page = self.client.get(reverse("scheduling:settings"))
        self.assertContains(page, "Timbrature")
        self.assertContains(page, "Incluso nel tuo piano")
        self.company.plan = "free"
        self.company.save()
        page = self.client.get(reverse("scheduling:settings"))
        self.assertContains(page, "9 € al mese")


class ClockInPageTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company(plan="pro")
        self.client.force_login(self.user)

    def test_page_is_closed_while_the_service_is_off(self):
        resp = self.client.get(reverse("scheduling:clock-in"), follow=True)
        self.assertContains(resp, "Le timbrature sono spente")
        self.assertNotContains(self.client.get(reverse("scheduling:week")),
                               "Timbrature")

    def test_page_and_menu_appear_when_on(self):
        self.company.clock_in_enabled = True
        self.company.save()
        page = self.client.get(reverse("scheduling:clock-in"))
        self.assertContains(page, "Servizio attivo")
        self.assertContains(self.client.get(reverse("scheduling:week")),
                            reverse("scheduling:clock-in"))

    def test_losing_the_plan_closes_the_page(self):
        self.company.clock_in_enabled = True
        self.company.plan = "free"
        self.company.save()
        resp = self.client.get(reverse("scheduling:clock-in"))
        self.assertEqual(resp.status_code, 302)

    def test_employees_do_not_see_it(self):
        from .helpers import make_staff
        from django.contrib.auth import get_user_model
        self.company.clock_in_enabled = True
        self.company.save()
        person = make_staff(self.company, "Anna")
        user = get_user_model().objects.create_user(
            email="anna@example.com", is_active=True)
        person.user = user
        person.save()
        self.client.force_login(user)
        resp = self.client.get(reverse("scheduling:clock-in"))
        self.assertEqual(resp.status_code, 302)
