"""Dipendenti abbinati alle sedi e una sola sede al giorno."""
from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase

from scheduling import dayplan
from scheduling.models import WorkShift

from .helpers import (
    add_location, dt, make_company, make_contract, make_shift, make_staff,
)

DAY = date(2026, 12, 7)  # lunedi'


class StaffLocationTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.first = self.company.owner.locations.first()
        self.second = add_location(self.company, "Centro")
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)

    def names(self, location):
        data = dayplan.day_data(self.company, DAY, location)
        return [row["name"] for row in data["employees"]]

    def shift(self, person, location, hour=9, end=13):
        return WorkShift(
            company=self.company, staff=person, location=location,
            start_at=dt(2026, 12, 7, hour), end_at=dt(2026, 12, 7, end),
        )

    def test_without_assignment_a_person_works_everywhere(self):
        self.assertTrue(self.anna.works_at(self.first))
        self.assertTrue(self.anna.works_at(self.second))

    def test_assignment_limits_the_places(self):
        self.anna.locations.add(self.second)
        self.assertFalse(self.anna.works_at(self.first))
        self.assertTrue(self.anna.works_at(self.second))

    def test_planner_lists_only_the_people_of_that_location(self):
        self.anna.locations.add(self.first)
        self.luca.locations.add(self.second)
        self.assertEqual(self.names(self.first), ["Anna"])
        self.assertEqual(self.names(self.second), ["Luca"])

    def test_people_without_assignment_appear_everywhere(self):
        self.anna.locations.add(self.first)
        self.assertEqual(sorted(self.names(self.first)), ["Anna", "Luca"])
        self.assertEqual(self.names(self.second), ["Luca"])

    def test_cannot_plan_a_person_in_a_location_not_assigned(self):
        self.anna.locations.add(self.first)
        with self.assertRaisesMessage(
            ValidationError, "non e' abbinato alla sede Centro"
        ):
            self.shift(self.anna, self.second).full_clean()
        self.shift(self.anna, self.first).full_clean()

    def test_old_shifts_survive_a_later_change_of_assignment(self):
        shift = make_shift(
            self.company, self.anna, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13),
            location=self.second,
        )
        self.anna.locations.add(self.first)
        shift.break_minutes = 15
        shift.save()  # nessun errore: il turno c'era gia'
        shift.refresh_from_db()
        self.assertEqual(shift.break_minutes, 15)
        # E la persona resta nell'elenco di quel giorno.
        self.assertIn("Anna", self.names(self.second))


class SameDayTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.first = self.company.owner.locations.first()
        self.second = add_location(self.company, "Centro")
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        make_shift(
            self.company, self.anna, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12),
            location=self.first,
        )

    def shift(self, hour, end, location, day=7):
        return WorkShift(
            company=self.company, staff=self.anna, location=location,
            start_at=dt(2026, 12, day, hour), end_at=dt(2026, 12, day, end),
        )

    def test_second_location_the_same_day_is_refused(self):
        with self.assertRaisesMessage(
            ValidationError, "ha gia' un turno in "
        ):
            self.shift(18, 22, self.second).full_clean()

    def test_same_location_twice_is_fine(self):
        self.shift(18, 22, self.first).full_clean()

    def test_another_day_is_fine(self):
        self.shift(9, 13, self.second, day=8).full_clean()

    def test_the_night_shift_counts_for_the_opening_day(self):
        # 01:00 di martedi' fa parte del lunedi' lavorativo.
        night = WorkShift(
            company=self.company, staff=self.anna, location=self.second,
            start_at=dt(2026, 12, 8, 1), end_at=dt(2026, 12, 8, 4),
        )
        with self.assertRaises(ValidationError):
            night.full_clean()

    def test_setting_allows_two_locations(self):
        self.company.two_locations_same_day = True
        self.company.save()
        self.shift(18, 22, self.second).full_clean()

    def test_planner_marks_who_is_already_elsewhere(self):
        data = dayplan.day_data(self.company, DAY, self.second)
        self.assertEqual(
            [row["name"] for row in data["employees"]],
            ["Anna (gia' a %s)" % self.first.name],
        )

    def test_saving_the_planner_reports_the_conflict(self):
        payload = {
            "date": DAY.isoformat(), "location": self.second.pk,
            "employees": [{
                "id": self.anna.pk, "deleted": [],
                "shifts": [{"id": None, "start": 18, "end": 22}],
            }],
        }
        with self.assertRaises(dayplan.PlanError) as caught:
            dayplan.save_day(self.company, DAY, self.second, payload)
        self.assertIn("ha gia' un turno in", caught.exception.errors[0])
        self.assertEqual(WorkShift.objects.count(), 1)


class StaffFormLocationTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)

    def test_single_location_hides_the_choice(self):
        page = self.client.get("/schedule/staff/add/")
        self.assertNotContains(page, 'name="locations"')

    def test_with_two_locations_the_owner_picks(self):
        second = add_location(self.company, "Centro")
        page = self.client.get("/schedule/staff/add/")
        self.assertContains(page, 'name="locations"', count=2)
        self.client.post("/schedule/staff/add/", {
            "first_name": "Anna", "locations": [second.pk],
        })
        person = self.company.staff.get()
        self.assertEqual(list(person.locations.all()), [second])

    def test_staff_list_shows_the_places(self):
        second = add_location(self.company, "Centro")
        make_staff(self.company, "Anna").locations.add(second)
        make_staff(self.company, "Luca")
        page = self.client.get("/schedule/staff/")
        self.assertContains(page, "Centro")
        self.assertContains(page, "tutte")

    def test_setting_is_offered_only_with_several_locations(self):
        self.assertNotContains(
            self.client.get("/schedule/settings/"), "due sedi lo stesso"
        )
        add_location(self.company, "Centro")
        self.assertContains(
            self.client.get("/schedule/settings/"), "due sedi lo stesso"
        )
