"""Settimana per sede: filtro, stampa, conferma e copia."""
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from scheduling import publishing, services
from scheduling.models import DayConfirmation, WorkShift

from .helpers import (
    add_location, dt, make_company, make_shift, make_staff,
)

MONDAY = date(2026, 12, 7)


class WeekByLocationTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.company.two_locations_same_day = True
        self.company.save()
        self.first = self.company.owner.locations.first()
        self.second = add_location(self.company, "Centro")
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)
        self.anna.locations.add(self.first)
        self.luca.locations.add(self.second)
        make_shift(self.company, self.anna, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), location=self.first, confirm=False)
        make_shift(self.company, self.luca, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 17), location=self.second, confirm=False)

    def names(self, locations):
        grid = services.week_grid(self.company, MONDAY, locations=locations)
        return [row["staff"].first_name for row in grid["rows"]]

    def test_all_locations_by_default(self):
        self.assertEqual(sorted(self.names(None)), ["Anna", "Luca"])

    def test_filter_keeps_only_that_location(self):
        self.assertEqual(self.names([self.first]), ["Anna"])
        self.assertEqual(self.names([self.second]), ["Luca"])

    def test_unassigned_people_show_in_every_location(self):
        make_staff(self.company, "Sara", weekly_hours=10)
        self.assertEqual(sorted(self.names([self.first])), ["Anna", "Sara"])

    def test_shifts_of_other_locations_are_not_shown(self):
        self.anna.locations.add(self.second)
        make_shift(self.company, self.anna, dt(2026, 12, 8, 9),
                   dt(2026, 12, 8, 13), location=self.second, confirm=False)
        grid = services.week_grid(
            self.company, MONDAY, locations=[self.first]
        )
        row = grid["rows"][0]
        self.assertEqual(sum(len(c["shifts"]) for c in row["cells"]), 1)
        self.assertEqual(row["hours"], Decimal("4.00"))
        self.assertEqual(row["hours_all"], Decimal("8.00"))

    def test_overtime_counts_every_location(self):
        # 16 ore nella prima sede (con quelle del lunedi') e 12 nella
        # seconda: 28 su 20 = 8 di straordinario, anche guardando una sola.
        self.anna.locations.add(self.second)
        for day in (8, 9, 10):
            make_shift(self.company, self.anna, dt(2026, 12, day, 18),
                       dt(2026, 12, day, 22), location=self.first,
                       confirm=False)
            make_shift(self.company, self.anna, dt(2026, 12, day, 9),
                       dt(2026, 12, day, 13), location=self.second,
                       confirm=False)
        grid = services.week_grid(
            self.company, MONDAY, locations=[self.first]
        )
        row = next(r for r in grid["rows"] if r["staff"] == self.anna)
        self.assertEqual(row["overtime"], Decimal("8.0"))

    def test_confirm_week_only_for_the_chosen_location(self):
        publishing.confirm_week(
            self.company, MONDAY, self.user, [self.first]
        )
        self.assertEqual(
            list(DayConfirmation.objects.values_list("location", flat=True)),
            [self.first.pk],
        )
        publishing.reopen_week(
            self.company, MONDAY, self.user, [self.second]
        )
        self.assertEqual(DayConfirmation.objects.count(), 1)
        publishing.reopen_week(self.company, MONDAY, self.user, [self.first])
        self.assertEqual(DayConfirmation.objects.count(), 0)

    def test_copy_week_only_for_the_chosen_location(self):
        copied, _ = services.copy_week(self.company, MONDAY, [self.first])
        self.assertEqual(copied, 1)
        nxt = MONDAY + timedelta(days=7)
        self.assertEqual(
            WorkShift.objects.filter(
                start_at__gte=dt(nxt.year, nxt.month, nxt.day, 0)
            ).count(), 1,
        )


class WeekViewByLocationTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.first = self.company.owner.locations.first()
        self.second = add_location(self.company, "Centro")
        make_staff(self.company, "Anna", weekly_hours=20).locations.add(
            self.first
        )
        make_staff(self.company, "Luca", weekly_hours=20).locations.add(
            self.second
        )
        self.client.force_login(self.user)

    def get(self, **params):
        params.setdefault("week", "2026-12-07")
        return self.client.get("/schedule/", params)

    def test_selector_and_title_with_several_locations(self):
        page = self.get(location=self.second.pk)
        self.assertContains(page, "Tutte le sedi")
        self.assertContains(page, "<strong>Centro</strong>", html=True)
        self.assertContains(page, "Luca")
        self.assertNotContains(page, "Anna")

    def test_all_locations_shows_everyone(self):
        page = self.get()
        self.assertContains(page, "Anna")
        self.assertContains(page, "Luca")

    def test_unknown_location_falls_back_to_all(self):
        page = self.get(location=99999)
        self.assertContains(page, "Anna")

    def test_no_selector_with_one_location(self):
        _, other = make_company("b@example.com", "Azienda B")
        client = self.client_class()
        client.force_login(other.owner.user)
        self.assertNotContains(
            client.get("/schedule/", {"week": "2026-12-07"}),
            "Tutte le sedi",
        )

    def test_week_confirm_form_keeps_the_location(self):
        make_shift(self.company, self.company.staff.get(first_name="Luca"),
                   dt(2026, 12, 7, 9), dt(2026, 12, 7, 13),
                   location=self.second, confirm=False)
        page = self.get(location=self.second.pk)
        self.assertContains(
            page, f'name="location" value="{self.second.pk}"'
        )
        self.client.post("/schedule/week/confirm/", {
            "week": "2026-12-07", "location": self.second.pk,
        })
        self.assertEqual(
            list(DayConfirmation.objects.values_list("location", flat=True)),
            [self.second.pk],
        )
