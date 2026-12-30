from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Location
from scheduling import services
from scheduling.models import Company, WorkShift

from .helpers import ROME, dt, make_company, make_shift, make_staff


class CompanyBootstrapTests(TestCase):
    def test_company_and_hidden_default_location_are_created(self):
        user, company = make_company(name="Pizza Veloce")
        self.assertEqual(company.name, "Pizza Veloce")
        self.assertEqual(company.plan, "free")
        location = Location.objects.get(owner=company.owner)
        self.assertEqual(location.name, services.DEFAULT_LOCATION_NAME)
        self.assertFalse(location.show_in_search_home)

    def test_it_is_idempotent(self):
        user, company = make_company()
        again = services.get_or_create_company(user)
        self.assertEqual(again.pk, company.pk)
        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(Location.objects.count(), 1)

    def test_user_without_owner_gets_none(self):
        user = get_user_model().objects.create_user(
            email="x@example.com", password="pass12345", is_active=True
        )
        self.assertIsNone(services.get_or_create_company(user))

    def test_name_falls_back_to_email(self):
        user, company = make_company(name="")
        self.assertEqual(company.name, "a@example.com")

    def sync(self, user, company):
        return services.get_or_create_company(user)

    def test_email_name_follows_the_profile_when_it_gets_filled(self):
        user, company = make_company(name="")
        self.assertEqual(company.name, "a@example.com")
        user.company_name = "Bar Roma"
        user.save()
        self.assertEqual(self.sync(user, company).name, "Bar Roma")

    def test_private_person_name_is_used_when_there_is_no_company(self):
        user, company = make_company(name="")
        user.first_name, user.last_name = "Mario", "Rossi"
        user.save()
        self.assertEqual(self.sync(user, company).name, "Mario Rossi")

    def test_a_name_chosen_by_the_owner_is_never_overwritten(self):
        user, company = make_company(name="Bar Roma")
        company.name = "Il mio locale"
        company.save()
        user.company_name = "Altro"
        user.save()
        self.assertEqual(self.sync(user, company).name, "Il mio locale")

    def test_dashboard_and_invite_email_show_the_name_not_the_email(self):
        user, company = make_company(name="")
        user.company_name = "Bar Roma"
        user.save()
        self.client.force_login(user)
        page = self.client.get(reverse("smd-dash:dash"))
        self.assertContains(page, "Bar Roma")
        self.assertNotContains(page, "<h2 class=\"mb-0\">a@example.com")



class WeekTests(TestCase):
    def test_monday_of_and_parse_week(self):
        self.assertEqual(services.monday_of(date(2026, 12, 6)), date(2026, 11, 30))
        self.assertEqual(
            services.parse_week("2026-12-09"), date(2026, 12, 7)
        )
        self.assertEqual(
            services.parse_week("non-una-data", today=date(2026, 12, 9)),
            date(2026, 12, 7),
        )

    def test_grid_totals_and_overnight_label(self):
        _, company = make_company()
        mario = make_staff(company, weekly_hours=Decimal("40"))
        make_shift(company, mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17),
                   break_minutes=30)
        make_shift(company, mario, dt(2026, 12, 8, 22), dt(2026, 12, 9, 6))

        grid = services.week_grid(company, date(2026, 12, 7))
        row = grid["rows"][0]
        self.assertEqual(row["hours"], Decimal("15.50"))
        self.assertFalse(row["over"])
        self.assertEqual(row["cells"][0]["shifts"][0]["label"], "09:00–17:00")
        self.assertTrue(row["cells"][1]["shifts"][0]["label"].endswith("(+1)"))
        self.assertEqual(grid["total_hours"], Decimal("15.50"))

    def test_hours_over_contract_are_flagged(self):
        _, company = make_company()
        mario = make_staff(company, weekly_hours=Decimal("4"))
        make_shift(company, mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        # 8 ore su 4 di contratto: 4 ore di straordinario nella settimana.
        row = services.week_grid(company, date(2026, 12, 7))["rows"][0]
        self.assertTrue(row["over"])

    def test_shifts_of_other_weeks_are_not_in_the_grid(self):
        _, company = make_company()
        mario = make_staff(company, weekly_hours=20)
        make_shift(company, mario, dt(2026, 12, 14, 9), dt(2026, 12, 14, 17))
        row = services.week_grid(company, date(2026, 12, 7))["rows"][0]
        self.assertEqual(row["hours"], Decimal("0"))

    def test_inactive_person_shows_only_if_has_shifts(self):
        _, company = make_company()
        ex = make_staff(company, "Ex", is_active=False)
        self.assertEqual(services.week_grid(company, date(2026, 12, 7))["rows"], [])
        make_shift(company, ex, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        rows = services.week_grid(company, date(2026, 12, 7))["rows"]
        self.assertEqual(len(rows), 1)

    def test_location_name_shown_only_with_several_locations(self):
        _, company = make_company()
        mario = make_staff(company)
        make_shift(company, mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        cell = services.week_grid(company, date(2026, 12, 7))["rows"][0]["cells"][0]
        self.assertEqual(cell["shifts"][0]["location"], "")

        Location.objects.create(
            owner=company.owner, name="Seconda", show_in_search_home=False
        )
        cell = services.week_grid(company, date(2026, 12, 7))["rows"][0]["cells"][0]
        self.assertEqual(cell["shifts"][0]["location"], services.DEFAULT_LOCATION_NAME)


class CopyWeekTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.mario = make_staff(self.company)

    def test_copies_to_the_following_week(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17),
                   break_minutes=30, job_title="Cassa")
        copied, skipped = services.copy_week(self.company, date(2026, 12, 7))
        self.assertEqual((copied, skipped), (1, 0))
        clone = WorkShift.objects.get(start_at__gt=dt(2026, 12, 8))
        self.assertEqual(clone.start_at.astimezone(ROME), dt(2026, 12, 14, 9))
        self.assertEqual(clone.break_minutes, 30)
        self.assertEqual(clone.job_title, "Cassa")

    def test_conflicts_are_skipped_not_fatal(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        make_shift(self.company, self.mario, dt(2026, 12, 14, 10), dt(2026, 12, 14, 12))
        copied, skipped = services.copy_week(self.company, date(2026, 12, 7))
        self.assertEqual((copied, skipped), (0, 1))

    def test_running_it_twice_does_not_duplicate(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        services.copy_week(self.company, date(2026, 12, 7))
        copied, skipped = services.copy_week(self.company, date(2026, 12, 7))
        self.assertEqual((copied, skipped), (0, 1))
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_inactive_staff_are_not_copied(self):
        ex = make_staff(self.company, "Ex")
        make_shift(self.company, ex, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        ex.is_active = False
        ex.save()
        copied, _ = services.copy_week(self.company, date(2026, 12, 7))
        self.assertEqual(copied, 0)

    def test_wall_clock_time_is_kept_across_daylight_saving(self):
        # Il 29 marzo 2026 in Italia si passa all'ora legale.
        make_shift(self.company, self.mario, dt(2026, 3, 27, 20), dt(2026, 3, 28, 2))
        services.copy_week(self.company, date(2026, 3, 23))
        clone = WorkShift.objects.order_by("start_at").last()
        self.assertEqual(clone.start_at.astimezone(ROME), dt(2026, 4, 3, 20))
        self.assertEqual(clone.end_at.astimezone(ROME), dt(2026, 4, 4, 2))


class WeekGridContractFilterTests(TestCase):
    """Nella griglia settimanale: solo chi ha un contratto nella settimana."""

    def setUp(self):
        _, self.company = make_company()
        self.monday = date(2026, 12, 7)

    def names(self):
        grid = services.week_grid(self.company, self.monday)
        return ([r["staff"].first_name for r in grid["rows"]],
                [p.first_name for p in grid["hidden"]])

    def test_expired_and_missing_contracts_are_hidden(self):
        make_staff(self.company, "Attivo", weekly_hours=20)
        old = make_staff(self.company, "Scaduto", weekly_hours=20)
        old.contracts.update(end_date=date(2026, 12, 6))
        make_staff(self.company, "Mai")
        future = make_staff(self.company, "Futuro", weekly_hours=20)
        future.contracts.update(start_date=date(2026, 12, 14))
        rows, hidden = self.names()
        self.assertEqual(rows, ["Attivo"])
        self.assertEqual(sorted(hidden), ["Futuro", "Mai", "Scaduto"])

    def test_contract_touching_the_week_is_shown(self):
        ends = make_staff(self.company, "Finisce", weekly_hours=20)
        ends.contracts.update(end_date=date(2026, 12, 7))
        starts = make_staff(self.company, "Inizia", weekly_hours=20)
        starts.contracts.update(start_date=date(2026, 12, 13))
        rows, hidden = self.names()
        self.assertEqual(sorted(rows), ["Finisce", "Inizia"])
        self.assertEqual(hidden, [])

    def test_expired_with_shifts_in_the_week_stays_visible(self):
        old = make_staff(self.company, "Scaduto", weekly_hours=20)
        old.contracts.update(end_date=date(2026, 12, 6))
        make_shift(self.company, old, dt(2026, 12, 8, 9), dt(2026, 12, 8, 13))
        rows, hidden = self.names()
        self.assertEqual((rows, hidden), (["Scaduto"], []))
        grid = services.week_grid(self.company, self.monday)
        self.assertTrue(grid["rows"][0]["no_contract"])

    def test_week_page_lists_hidden_people(self):
        user = self.company.owner.user
        self.client.force_login(user)
        make_staff(self.company, "Mai")
        page = self.client.get(reverse("scheduling:week"),
                               {"week": "2026-12-07"})
        self.assertContains(page, "senza contratto in questa settimana")
        self.assertContains(page, "Mai")
        self.assertNotContains(page, 'class="staff-col">Mai')
