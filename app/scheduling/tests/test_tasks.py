from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from scheduling import dayplan, services
from scheduling.models import Task, WorkShift

from .helpers import (
    add_location, dt, make_company, make_shift, make_staff,
)

DAY = date(2026, 12, 7)


class Base(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.location = self.company.owner.locations.first() or \
            add_location(self.company, "Sede")
        self.mario = make_staff(self.company, "Mario", weekly_hours=40)
        self.kitchen = Task.objects.create(
            company=self.company, location=self.location, name="Cucina",
            color="#ef4444")
        self.training = Task.objects.create(
            company=self.company, location=self.location, name="Formazione",
            color="#0ea5e9")

    def save(self, rows):
        return dayplan.save_day(self.company, DAY, self.location, {
            "date": DAY.isoformat(), "location": self.location.pk,
            "employees": [{"id": self.mario.pk, "shifts": rows,
                           "deleted": []}],
        })


class SaveDayTasks(Base):
    def test_day_can_be_split_in_tasks(self):
        data = self.save([
            {"id": None, "start": 9, "end": 13, "task": self.kitchen.pk},
            {"id": None, "start": 13, "end": 15, "task": self.training.pk},
        ])
        tasks = [s["task"] for s in data["employees"][0]["shifts"]]
        self.assertEqual(tasks, [self.kitchen.pk, self.training.pk])
        self.assertEqual(
            [t["name"] for t in data["tasks"]], ["Cucina", "Formazione"])

    def test_task_of_an_existing_shift_can_change_or_clear(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                           dt(2026, 12, 7, 13), task=self.kitchen)
        self.save([{"id": shift.pk, "start": 9, "end": 13,
                    "task": self.training.pk}])
        shift = WorkShift.objects.get()
        self.assertEqual(shift.task, self.training)
        self.save([{"id": shift.pk, "start": 9, "end": 13, "task": None}])
        self.assertIsNone(WorkShift.objects.get().task)

    def test_missing_task_key_keeps_the_old_one(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                           dt(2026, 12, 7, 13), task=self.kitchen)
        self.save([{"id": shift.pk, "start": 9, "end": 13}])
        self.assertEqual(WorkShift.objects.get().task, self.kitchen)

    def test_task_of_another_location_is_refused(self):
        other = add_location(self.company)
        foreign = Task.objects.create(
            company=self.company, location=other, name="Bar")
        with self.assertRaises(dayplan.PlanError):
            self.save([{"id": None, "start": 9, "end": 13,
                        "task": foreign.pk}])
        with self.assertRaises(dayplan.PlanError):
            self.save([{"id": None, "start": 9, "end": 13, "task": "x"}])
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_task_of_another_company_is_refused(self):
        _, company_b = make_company("b@example.com", "B")
        loc_b = add_location(company_b, "B1")
        foreign = Task.objects.create(
            company=company_b, location=loc_b, name="Altro")
        with self.assertRaises(dayplan.PlanError):
            self.save([{"id": None, "start": 9, "end": 13,
                        "task": foreign.pk}])

    def test_deleting_a_task_keeps_the_shift(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), task=self.kitchen)
        self.kitchen.delete()
        self.assertIsNone(WorkShift.objects.get().task)

    def test_model_rejects_task_from_another_location(self):
        other = add_location(self.company)
        foreign = Task.objects.create(
            company=self.company, location=other, name="Bar")
        with self.assertRaises(ValidationError):
            make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                       dt(2026, 12, 7, 13), location=self.location,
                       task=foreign)

    def test_copy_week_keeps_the_task(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), task=self.kitchen)
        services.copy_week(self.company, DAY)
        copy = WorkShift.objects.get(start_at__gt=dt(2026, 12, 10))
        self.assertEqual(copy.task, self.kitchen)

    def test_week_grid_and_print_show_the_task(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), task=self.kitchen)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("scheduling:week") + "?week=2026-12-07")
        self.assertContains(page, "Cucina")
        page = self.client.get(
            reverse("scheduling:day-print") + "?date=2026-12-07")
        self.assertContains(page, "Cucina")


class TaskPages(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.owner)

    def test_create_edit_delete(self):
        url = reverse("scheduling:tasks")
        response = self.client.post(url, {
            "location": self.location.pk, "name": "Sala",
            "color": "#10b981", "is_active": "on"})
        self.assertRedirects(response, url)
        sala = Task.objects.get(name="Sala")
        self.assertEqual(sala.company, self.company)

        edit = reverse("scheduling:task-edit", args=[sala.pk])
        self.client.post(edit, {
            "location": self.location.pk, "name": "Sala grande",
            "color": "#10b981", "is_active": "on"})
        sala.refresh_from_db()
        self.assertEqual(sala.name, "Sala grande")

        self.client.post(reverse("scheduling:task-delete", args=[sala.pk]))
        self.assertFalse(Task.objects.filter(pk=sala.pk).exists())

    def test_duplicate_name_and_bad_color(self):
        url = reverse("scheduling:tasks")
        page = self.client.post(url, {
            "location": self.location.pk, "name": "cucina",
            "color": "#ef4444", "is_active": "on"})
        self.assertContains(page, "Esiste gia")
        page = self.client.post(url, {
            "location": self.location.pk, "name": "Nuova",
            "color": "rosso", "is_active": "on"})
        self.assertEqual(Task.objects.filter(name="Nuova").count(), 0)
        self.assertEqual(page.status_code, 200)

    def test_cannot_touch_other_company_tasks(self):
        other_user, company_b = make_company("b@example.com", "B")
        loc_b = add_location(company_b, "B1")
        foreign = Task.objects.create(
            company=company_b, location=loc_b, name="Altro")
        edit = reverse("scheduling:task-edit", args=[foreign.pk])
        self.assertEqual(self.client.get(edit).status_code, 404)
        delete = reverse("scheduling:task-delete", args=[foreign.pk])
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.assertTrue(Task.objects.filter(pk=foreign.pk).exists())

    def test_cannot_create_task_in_foreign_location(self):
        _, company_b = make_company("b@example.com", "B")
        loc_b = add_location(company_b, "B1")
        self.client.post(reverse("scheduling:tasks"), {
            "location": loc_b.pk, "name": "Intruso",
            "color": "#000000", "is_active": "on"})
        self.assertFalse(Task.objects.filter(name="Intruso").exists())

    def test_staff_cannot_open_the_page(self):
        anna = make_staff(self.company, "Anna")
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_user(
            email="anna@example.com", password="pass12345", is_active=True)
        anna.user = user
        anna.save()
        self.client.force_login(user)
        response = self.client.get(reverse("scheduling:tasks"))
        self.assertNotEqual(response.status_code, 200)
