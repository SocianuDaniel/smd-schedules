from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase

from scheduling import plans
from scheduling.models import Notification, StaffMember

from .helpers import fill_profile, make_company, make_staff

TODAY = date(2026, 12, 26)


class PlanRulesTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()

    def set_plan(self, plan, until=None):
        self.company.plan = plan
        self.company.plan_until = until
        self.company.save()

    def test_limits_per_plan(self):
        for plan, staff, locations in (
            ("free", 10, 1), ("pro", 30, 3), ("business", 100, 10),
        ):
            self.set_plan(plan)
            self.assertEqual(plans.limit(self.company, "max_staff"), staff)
            self.assertEqual(
                plans.limit(self.company, "max_locations"), locations
            )

    def test_expired_plan_falls_back_to_free(self):
        self.set_plan("pro", TODAY - timedelta(days=1))
        self.assertEqual(plans.effective(self.company, TODAY), "free")
        self.set_plan("pro", TODAY)  # l'ultimo giorno vale ancora
        self.assertEqual(plans.effective(self.company, TODAY), "pro")
        self.set_plan("pro", None)  # senza scadenza
        self.assertEqual(plans.effective(self.company, TODAY), "pro")

    def test_days_left(self):
        self.set_plan("pro", TODAY + timedelta(days=5))
        self.assertEqual(plans.days_left(self.company, TODAY), 5)
        self.set_plan("free")
        self.assertIsNone(plans.days_left(self.company, TODAY))

    def test_clock_in_is_included_or_bought(self):
        self.assertFalse(plans.allows(self.company, "clock_in"))
        self.company.clock_in_extra = True
        self.assertTrue(plans.allows(self.company, "clock_in"))
        self.company.clock_in_extra = False
        self.set_plan("pro")
        self.assertTrue(plans.allows(self.company, "clock_in"))
        self.assertFalse(plans.allows(self.company, "org_units"))


class TrialTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()

    def test_trial_starts_once_for_30_days(self):
        self.assertTrue(plans.trial_available(self.company))
        self.assertTrue(plans.start_trial(self.company, TODAY))
        self.company.refresh_from_db()
        self.assertEqual(self.company.plan, "pro")
        self.assertEqual(self.company.plan_until, TODAY + timedelta(days=30))
        self.assertTrue(self.company.trial_used)
        self.assertFalse(plans.start_trial(self.company, TODAY))

    def test_trial_not_offered_again_after_the_end(self):
        plans.start_trial(self.company, TODAY)
        plans.check_expiry(self.company, TODAY + timedelta(days=31))
        self.company.refresh_from_db()
        self.assertEqual(self.company.plan, "free")
        self.assertFalse(plans.trial_available(self.company))
        self.assertFalse(plans.start_trial(self.company, TODAY))

    def test_paid_plan_has_no_trial(self):
        self.company.plan = "business"
        self.company.save()
        self.assertFalse(plans.trial_available(self.company))

    def test_reminders_7_days_1_day_and_end(self):
        plans.start_trial(self.company, TODAY)
        titles = lambda: list(  # noqa: E731
            Notification.objects.filter(company=self.company)
            .order_by("id").values_list("title", flat=True)
        )
        plans.check_expiry(self.company, TODAY + timedelta(days=10))
        self.assertEqual(titles(), [])
        plans.check_expiry(self.company, TODAY + timedelta(days=23))
        self.assertEqual(titles(), ["Il piano Pro scade tra 7 giorni"])
        plans.check_expiry(self.company, TODAY + timedelta(days=24))
        self.assertEqual(len(titles()), 1)  # niente doppioni
        plans.check_expiry(self.company, TODAY + timedelta(days=29))
        self.assertEqual(titles()[-1], "Il piano Pro scade domani")
        plans.check_expiry(self.company, TODAY + timedelta(days=29))
        self.assertEqual(len(titles()), 2)
        plans.check_expiry(self.company, TODAY + timedelta(days=31))
        self.assertEqual(titles()[-1], "Il piano Pro e' terminato")
        plans.check_expiry(self.company, TODAY + timedelta(days=40))
        self.assertEqual(len(titles()), 3)

    def test_data_is_kept_but_limits_apply_after_the_end(self):
        plans.start_trial(self.company, TODAY)
        for index in range(12):
            make_staff(self.company, f"P{index}")
        plans.check_expiry(self.company, TODAY + timedelta(days=31))
        self.company.refresh_from_db()
        self.assertEqual(self.company.staff.filter(is_active=True).count(), 12)
        self.assertFalse(plans.can_add_staff(self.company))
        with self.assertRaises(ValidationError):
            StaffMember(
                company=self.company, first_name="Nuovo"
            ).full_clean()


class PlanPageTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        fill_profile(self.user)
        self.client.force_login(self.user)

    def test_trial_needs_a_complete_profile(self):
        self.user.mobile_phone = ""
        self.user.save()
        page = self.client.get("/schedule/piano/")
        self.assertContains(page, "Completa il profilo")
        self.assertContains(page, "numero di telefono")
        self.assertNotContains(page, "Prova Pro 30 giorni gratis")
        resp = self.client.post("/schedule/piano/prova/", follow=True)
        self.assertContains(resp, "completa prima il profilo")
        self.company.refresh_from_db()
        self.assertFalse(self.company.trial_used)
        self.assertEqual(self.company.plan, "free")

    def test_name_or_first_and_last_name_is_enough(self):
        self.user.company_name = ""
        self.user.first_name = "Mario"
        self.user.save()
        self.assertEqual(plans.profile_gaps(self.user),
                         ["ragione sociale oppure nome e cognome"])
        self.user.last_name = "Rossi"
        self.user.save()
        self.assertEqual(plans.profile_gaps(self.user), [])

    def test_page_shows_plan_and_trial_button(self):
        page = self.client.get("/schedule/piano/")
        self.assertContains(page, "Piano Gratuito")
        self.assertContains(page, "Prova Pro 30 giorni gratis")
        self.assertContains(page, "19 €")

    def test_trial_button_starts_the_trial(self):
        resp = self.client.post("/schedule/piano/prova/", follow=True)
        self.assertContains(resp, "Piano Pro")
        self.assertContains(resp, "mancano 30 giorni")
        self.assertNotContains(resp, "Prova Pro 30 giorni gratis")
        self.company.refresh_from_db()
        self.assertTrue(self.company.trial_used)

    def test_trial_needs_post(self):
        self.assertEqual(
            self.client.get("/schedule/piano/prova/").status_code, 405
        )

    def test_page_warns_when_over_the_limit(self):
        for index in range(11):
            make_staff(self.company, f"P{index}")
        page = self.client.get("/schedule/piano/")
        self.assertContains(page, "Sei sopra il limite del piano")

    def test_other_accounts_cannot_start_a_trial(self):
        self.client.logout()
        resp = self.client.post("/schedule/piano/prova/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("login", resp["Location"])

    def test_menu_has_the_plan_link(self):
        page = self.client.get("/schedule/piano/")
        self.assertContains(page, "Il mio piano")
