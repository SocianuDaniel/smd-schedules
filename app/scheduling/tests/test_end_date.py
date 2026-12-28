from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from scheduling import dayplan, services
from scheduling.models import ShiftToReassign, StaffMember, WorkShift

from .helpers import PASSWORD, ROME, make_company, make_shift, make_staff


def day(offset):
    return timezone.localdate(timezone=ROME) + timedelta(days=offset)


def at(offset, hour):
    from datetime import datetime
    d = day(offset)
    return datetime(d.year, d.month, d.day, hour, tzinfo=ROME)


class Base(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.location = self.company.owner.locations.first()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        self.client.force_login(self.owner)

    def edit(self, **data):
        payload = {
            "first_name": "Anna", "last_name": "", "email": "",
            "job_title": "", "is_active": "on", "end_date": "",
        }
        payload.update(data)
        return self.client.post(
            reverse("scheduling:staff-edit", args=[self.anna.pk]), payload)


class ModelTests(Base):
    def test_no_new_shift_after_the_last_day(self):
        self.anna.end_date = day(3)
        self.anna.save()
        make_shift(self.company, self.anna, at(3, 9), at(3, 13),
                   location=self.location)
        with self.assertRaises(ValidationError):
            make_shift(self.company, self.anna, at(4, 9), at(4, 13),
                       location=self.location)

    def test_employed_on(self):
        self.anna.end_date = day(3)
        self.assertTrue(self.anna.employed_on(day(3)))
        self.assertFalse(self.anna.employed_on(day(4)))
        self.anna.end_date = None
        self.assertTrue(self.anna.employed_on(day(400)))


class FormTests(Base):
    def test_deactivating_without_date_means_from_today(self):
        past = make_shift(self.company, self.anna, at(-2, 9), at(-2, 13),
                          location=self.location)
        future = make_shift(self.company, self.anna, at(2, 9), at(2, 13),
                            location=self.location)
        self.edit(is_active="")
        self.anna.refresh_from_db()
        self.assertFalse(self.anna.is_active)
        self.assertEqual(self.anna.end_date, day(0))
        # lo storico resta, il futuro diventa "da riassegnare"
        self.assertTrue(WorkShift.objects.filter(pk=past.pk).exists())
        self.assertFalse(WorkShift.objects.filter(pk=future.pk).exists())
        self.assertEqual(ShiftToReassign.objects.filter(
            staff=self.anna).count(), 1)

    def test_future_last_day_keeps_person_active_until_then(self):
        keep = make_shift(self.company, self.anna, at(2, 9), at(2, 13),
                          location=self.location)
        gone = make_shift(self.company, self.anna, at(6, 9), at(6, 13),
                          location=self.location)
        page = self.edit(end_date=day(3).isoformat())
        self.assertEqual(page.status_code, 302)
        self.anna.refresh_from_db()
        self.assertTrue(self.anna.is_active)
        self.assertTrue(WorkShift.objects.filter(pk=keep.pk).exists())
        self.assertFalse(WorkShift.objects.filter(pk=gone.pk).exists())

    def test_past_date_with_active_is_refused(self):
        page = self.edit(end_date=day(-5).isoformat())
        self.assertEqual(page.status_code, 200)
        self.anna.refresh_from_db()
        self.assertIsNone(self.anna.end_date)


class ScheduleTests(Base):
    def test_planner_keeps_history_of_former_staff(self):
        make_shift(self.company, self.anna, at(-3, 9), at(-3, 13),
                   location=self.location)
        self.anna.end_date = day(-1)
        self.anna.is_active = False
        self.anna.save()
        data = dayplan.day_data(self.company, day(-3), self.location)
        names = [e["name"] for e in data["employees"]]
        self.assertIn("Anna", names)
        # dopo l'ultimo giorno non e' piu' disponibile
        data = dayplan.day_data(self.company, day(1), self.location)
        self.assertNotIn("Anna", [e["name"] for e in data["employees"]])

    def test_active_person_not_listed_after_last_day(self):
        self.anna.end_date = day(2)
        self.anna.save()
        before = dayplan.day_data(self.company, day(2), self.location)
        after = dayplan.day_data(self.company, day(3), self.location)
        self.assertIn("Anna", [e["name"] for e in before["employees"]])
        self.assertNotIn("Anna", [e["name"] for e in after["employees"]])

    def test_cannot_save_shift_after_last_day(self):
        self.anna.end_date = day(2)
        self.anna.save()
        payload = {
            "date": day(3).isoformat(), "location": self.location.pk,
            "employees": [{"id": self.anna.pk, "deleted": [], "shifts": [
                {"id": None, "start": 9, "end": 13}]}],
        }
        with self.assertRaises(dayplan.PlanError):
            dayplan.save_day(self.company, day(3), self.location, payload)

    def test_week_grid_history_and_ended_cells(self):
        monday = services.monday_of(day(0))
        make_shift(self.company, self.anna, at(-20, 9), at(-20, 13),
                   location=self.location)
        self.anna.end_date = day(-10)
        self.anna.is_active = False
        self.anna.save()
        old = services.monday_of(day(-20))
        names = [r["staff"].full_name
                 for r in services.week_grid(self.company, old)["rows"]]
        self.assertIn("Anna", names)
        names = [r["staff"].full_name
                 for r in services.week_grid(self.company, monday)["rows"]]
        self.assertNotIn("Anna", names)

    def test_week_grid_marks_days_after_last_day(self):
        monday = services.monday_of(day(0))
        self.anna.end_date = monday + timedelta(days=2)
        self.anna.save()
        row = services.week_grid(self.company, monday)["rows"][0]
        flags = [c["ended"] for c in row["cells"]]
        self.assertEqual(flags, [False, False, False] + [True] * 4)
        # il contratto conta solo i 3 giorni di lavoro (circa 40 h / 7 * 3)
        self.assertEqual(round(float(row["contract"]), 1), 17.2)


class AccessTests(Base):
    def test_account_closed_after_last_day(self):
        user = get_user_model().objects.create_user(
            email="anna@example.com", password=PASSWORD, is_active=True)
        self.anna.user = user
        self.anna.end_date = day(-1)
        self.anna.save()
        self.client.force_login(user)
        response = self.client.get(reverse("scheduling:me"))
        self.assertEqual(response.status_code, 302)
        self.anna.refresh_from_db()
        self.assertFalse(self.anna.is_active)

    def test_owner_visit_closes_ended_staff(self):
        self.anna.end_date = day(-1)
        self.anna.save()
        self.client.get(reverse("scheduling:staff-list"))
        self.anna.refresh_from_db()
        self.assertFalse(self.anna.is_active)
        self.assertEqual(StaffMember.objects.filter(
            is_active=True, company=self.company).count(), 0)
