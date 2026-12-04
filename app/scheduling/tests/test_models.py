from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from scheduling.models import StaffMember, WorkShift

from .helpers import add_location, dt, make_company, make_shift, make_staff


class WorkShiftTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.mario = make_staff(self.company)

    def test_overlap_is_blocked_across_locations(self):
        second = add_location(self.company)
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        with self.assertRaises(ValidationError):
            make_shift(
                self.company, self.mario,
                dt(2026, 12, 7, 12), dt(2026, 12, 7, 16), location=second,
            )

    def test_adjacent_shifts_are_allowed(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        make_shift(self.company, self.mario, dt(2026, 12, 7, 13), dt(2026, 12, 7, 17))
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_overnight_shift_is_valid_and_blocks_next_morning(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 22), dt(2026, 12, 8, 6))
        with self.assertRaises(ValidationError):
            make_shift(
                self.company, self.mario,
                dt(2026, 12, 8, 5), dt(2026, 12, 8, 8),
            )

    def test_other_people_can_work_at_the_same_time(self):
        luca = make_staff(self.company, "Luca")
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        make_shift(self.company, luca, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_end_must_be_after_start(self):
        with self.assertRaises(ValidationError):
            make_shift(self.company, self.mario, dt(2026, 12, 7, 13), dt(2026, 12, 7, 9))

    def test_maximum_duration(self):
        with self.assertRaises(ValidationError):
            make_shift(self.company, self.mario, dt(2026, 12, 7, 6), dt(2026, 12, 7, 23))

    def test_break_must_be_shorter_than_shift(self):
        with self.assertRaises(ValidationError):
            make_shift(
                self.company, self.mario,
                dt(2026, 12, 7, 9), dt(2026, 12, 7, 10), break_minutes=60,
            )

    def test_net_hours_subtract_break(self):
        shift = make_shift(
            self.company, self.mario,
            dt(2026, 12, 7, 9), dt(2026, 12, 7, 17), break_minutes=30,
        )
        self.assertEqual(shift.net_hours, Decimal("7.50"))

    def test_staff_of_another_company_is_rejected(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        with self.assertRaises(ValidationError):
            make_shift(self.company, stranger, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))

    def test_location_of_another_company_is_rejected(self):
        _, other = make_company("b@example.com", "Azienda B")
        with self.assertRaises(ValidationError):
            make_shift(
                self.company, self.mario,
                dt(2026, 12, 7, 9), dt(2026, 12, 7, 13),
                location=other.owner.locations.first(),
            )

    def test_editing_a_shift_does_not_conflict_with_itself(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        shift.note = "aggiornato"
        shift.save()
        self.assertEqual(WorkShift.objects.get().note, "aggiornato")


class StaffLimitTests(TestCase):
    def setUp(self):
        _, self.company = make_company()

    def fill(self, count):
        for i in range(count):
            make_staff(self.company, f"P{i}")

    def test_free_plan_blocks_the_eleventh_active_person(self):
        self.fill(10)
        extra = StaffMember(company=self.company, first_name="Undicesimo")
        with self.assertRaises(ValidationError):
            extra.full_clean()

    def test_inactive_people_do_not_count(self):
        self.fill(10)
        extra = StaffMember(
            company=self.company, first_name="Ex", is_active=False
        )
        extra.full_clean()

    def test_reactivating_over_the_limit_is_blocked(self):
        self.fill(10)
        ex = StaffMember.objects.create(
            company=self.company, first_name="Ex", is_active=False
        )
        ex.is_active = True
        with self.assertRaises(ValidationError):
            ex.full_clean()

    def test_higher_plan_has_no_such_limit(self):
        self.company.plan = "business"
        self.company.save()
        self.fill(11)
        self.assertEqual(self.company.staff.count(), 11)

    def test_editing_an_active_person_is_allowed_after_a_downgrade(self):
        self.company.plan = "business"
        self.company.save()
        self.fill(11)
        self.company.plan = "free"
        self.company.save()
        person = self.company.staff.first()
        person.last_name = "Rossi"
        person.full_clean()
