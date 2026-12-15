from datetime import date
from decimal import Decimal

from django.urls import reverse
from django.test import TestCase

from scheduling.tests.helpers import (
    dt, make_company, make_contract, make_shift, make_staff,
)


class OwnerDashboardTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)
        self.url = reverse("smd-dash:dash")
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=10)
        self.sara = make_staff(self.company, "Sara")
        for day in (7, 8, 9):
            make_shift(self.company, self.anna, dt(2026, 12, day, 9),
                       dt(2026, 12, day, 17))  # 24 ore
        make_shift(self.company, self.luca, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13))

    def stats(self, week="2026-12-07"):
        response = self.client.get(self.url, {"week": week})
        self.assertEqual(response.status_code, 200)
        return response, response.context["stats"]

    def test_totals(self):
        _, stats = self.stats()
        self.assertEqual(stats["staff_count"], 3)
        self.assertEqual(stats["location_count"], 1)
        self.assertEqual(stats["shift_count"], 4)
        self.assertEqual(stats["scheduled_people"], 2)
        self.assertEqual(stats["total_hours"], Decimal("28.00"))
        self.assertEqual(stats["contract_hours"], Decimal("30.0"))
        self.assertEqual(stats["overtime_hours"], Decimal("4.0"))
        self.assertEqual([r["staff"] for r in stats["overtime_rows"]],
                         [self.anna])

    def test_per_location(self):
        from core.models import Location
        second = Location.objects.create(
            owner=self.company.owner, name="Seconda",
            show_in_search_home=False)
        make_shift(self.company, self.luca, dt(2026, 12, 8, 9),
                   dt(2026, 12, 8, 11), location=second)
        _, stats = self.stats()
        places = {p["location"].name: p for p in stats["locations"]}
        self.assertEqual(places["Seconda"]["shifts"], 1)
        self.assertEqual(places["Seconda"]["hours"], Decimal("2.00"))
        self.assertEqual(places["Seconda"]["people"], 1)
        main = [p for n, p in places.items() if n != "Seconda"][0]
        self.assertEqual(main["shifts"], 4)
        self.assertEqual(main["people"], 2)

    def test_alerts(self):
        _, stats = self.stats()
        self.assertEqual(stats["no_contract"], [self.sara])
        self.assertEqual(stats["unscheduled"], [self.sara])
        make_contract(self.company, self.sara, 12, date(2026, 12, 1),
                      date(2026, 12, 20), kind="variation")
        _, stats = self.stats()
        self.assertEqual(stats["no_contract"], [])

    def test_other_weeks_and_bad_value(self):
        _, stats = self.stats("2026-12-14")
        self.assertEqual(stats["shift_count"], 0)
        self.assertEqual(stats["overtime_hours"], Decimal("0"))
        response, _ = self.stats("boh")
        self.assertContains(response, "Straordinario")

    def test_other_company_data_is_not_counted(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo", weekly_hours=1)
        make_shift(other, stranger, dt(2026, 12, 7, 9), dt(2026, 12, 7, 19))
        _, stats = self.stats()
        self.assertEqual(stats["shift_count"], 4)
        self.assertEqual(stats["staff_count"], 3)

    def test_page_renders_numbers(self):
        response, _ = self.stats()
        self.assertContains(response, "Azienda A")
        self.assertContains(response, "Anna")
        self.assertContains(response, "senza contratto in vigore")

    def test_anonymous_goes_to_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
