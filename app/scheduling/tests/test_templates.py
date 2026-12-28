import json
from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from scheduling import dayplan, daytemplates, plans
from scheduling.models import DayTemplate, TemplateSlot, WorkShift

from .helpers import (
    ROME, add_location, dt, make_company, make_shift, make_staff,
)

DAY = date(2026, 12, 7)  # lunedi'


class TemplateServiceTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna")
        self.luca = make_staff(self.company, "Luca")
        make_shift(self.company, self.anna, dt(2026, 12, 7, 7),
                   dt(2026, 12, 7, 15), break_minutes=30, job_title="Cassa")
        make_shift(self.company, self.luca, dt(2026, 12, 7, 22),
                   dt(2026, 12, 8, 2), job_title="Cucina")

    def save(self, name="Feriale", **kwargs):
        return daytemplates.save_from_day(
            self.company, name, DAY, self.location, **kwargs)

    def test_slots_come_from_the_saved_day_without_people(self):
        templates = self.save()
        self.assertEqual(len(templates), 1)
        self.assertEqual(templates[0]["name"], "Feriale")
        self.assertEqual(templates[0]["slots"], [
            {"start": 7.0, "duration": 8.0, "break_minutes": 30,
             "job_title": "Cassa", "task": None},
            {"start": 22.0, "duration": 4.0, "break_minutes": 0,
             "job_title": "Cucina", "task": None},
        ])

    def test_only_that_location_and_day_count(self):
        self.company.two_locations_same_day = True
        self.company.save()
        other = add_location(self.company)
        make_shift(self.company, self.anna, dt(2026, 12, 7, 18),
                   dt(2026, 12, 7, 20), location=other)
        make_shift(self.company, self.anna, dt(2026, 12, 8, 9),
                   dt(2026, 12, 8, 12))
        self.assertEqual(len(self.save()[0]["slots"]), 2)

    def test_inactive_staff_shifts_are_left_out(self):
        self.luca.is_active = False
        self.luca.save()
        self.assertEqual(len(self.save()[0]["slots"]), 1)

    def test_night_shift_keeps_wall_clock_across_dst(self):
        # 28 marzo 2026: la notte dopo c'e' il cambio d'ora (02:00 -> 03:00).
        make_shift(self.company, self.anna, dt(2026, 3, 28, 22),
                   dt(2026, 3, 29, 6))
        templates = daytemplates.save_from_day(
            self.company, "Notte", date(2026, 3, 28), self.location)
        slot = [t for t in templates if t["name"] == "Notte"][0]["slots"][0]
        self.assertEqual((slot["start"], slot["duration"]), (22.0, 8.0))

    def test_needs_a_name_and_some_shifts(self):
        for bad in ("", "   ", None, 5):
            with self.assertRaises(daytemplates.TemplateError):
                self.save(name=bad)
        with self.assertRaises(daytemplates.TemplateError) as ctx:
            daytemplates.save_from_day(
                self.company, "Vuoto", date(2026, 12, 20), self.location)
        self.assertIn("Non ci sono turni", ctx.exception.message)
        with self.assertRaises(daytemplates.TemplateError):
            self.save(name="x" * 61)
        self.assertFalse(DayTemplate.objects.exists())

    def test_same_name_needs_replace(self):
        self.save()
        with self.assertRaises(daytemplates.TemplateError) as ctx:
            self.save(name="feriale")  # maiuscole/minuscole non contano
        self.assertEqual(ctx.exception.status, 409)
        WorkShift.objects.filter(staff=self.luca).delete()
        templates = self.save(name="feriale", replace=True)
        self.assertEqual(len(templates), 1)
        self.assertEqual(len(templates[0]["slots"]), 1)
        self.assertEqual(TemplateSlot.objects.count(), 1)

    def test_plan_limit(self):
        for number in range(3):
            self.save(name=f"T{number}")
        with self.assertRaises(daytemplates.TemplateError) as ctx:
            self.save(name="T3")
        self.assertIn("numero massimo", ctx.exception.message)
        # Sostituire uno esistente e' sempre possibile.
        self.save(name="T1", replace=True)
        self.assertEqual(DayTemplate.objects.count(), 3)
        self.company.plan = "pro"
        self.company.save()
        self.save(name="T3")
        self.assertTrue(plans.can_add_template(self.company))

    def test_delete_and_isolation(self):
        self.save()
        _, other = make_company("b@example.com", "Azienda B")
        with self.assertRaises(daytemplates.TemplateError) as ctx:
            daytemplates.delete(other, DayTemplate.objects.get().pk)
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(daytemplates.template_list(other), [])
        self.assertEqual(daytemplates.delete(self.company,
                                             DayTemplate.objects.get().pk), [])
        self.assertFalse(TemplateSlot.objects.exists())

    def test_day_data_carries_templates_and_job_titles(self):
        self.save()
        data = dayplan.day_data(self.company, DAY, self.location)
        self.assertEqual(data["templates"][0]["name"], "Feriale")
        self.assertEqual(data["employees"][0]["job_title"], "")


class NewShiftDetailsTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna")

    def save(self, shifts):
        return dayplan.save_day(self.company, DAY, self.location, {
            "date": DAY.isoformat(), "location": self.location.pk,
            "employees": [{"id": self.anna.pk, "deleted": [],
                           "shifts": shifts}],
        })

    def test_new_shift_keeps_job_title_and_break(self):
        self.save([{"id": None, "start": 9, "end": 17,
                    "job_title": " Cassa ", "break_minutes": 30}])
        shift = WorkShift.objects.get()
        self.assertEqual((shift.job_title, shift.break_minutes), ("Cassa", 30))

    def test_break_not_shorter_than_the_shift_is_dropped(self):
        self.save([{"id": None, "start": 9, "end": 10, "break_minutes": 90}])
        self.assertEqual(WorkShift.objects.get().break_minutes, 0)

    def test_existing_shifts_ignore_the_details(self):
        shift = make_shift(self.company, self.anna, dt(2026, 12, 7, 9),
                           dt(2026, 12, 7, 17), break_minutes=45,
                           job_title="Sala")
        self.save([{"id": shift.pk, "start": 9, "end": 17,
                    "job_title": "Altro", "break_minutes": 5}])
        shift.refresh_from_db()
        self.assertEqual((shift.job_title, shift.break_minutes), ("Sala", 45))

    def test_invalid_details_are_rejected(self):
        for bad in ({"job_title": 5}, {"job_title": "x" * 101},
                    {"break_minutes": -1}, {"break_minutes": 601},
                    {"break_minutes": "30"}, {"break_minutes": True}):
            item = {"id": None, "start": 9, "end": 17}
            item.update(bad)
            with self.assertRaises(dayplan.PlanError):
                self.save([item])
        self.assertFalse(WorkShift.objects.exists())

    def test_template_slot_can_be_assigned_over_midnight(self):
        self.save([{"id": None, "start": 22, "end": 26, "job_title": "Notte"}])
        shift = WorkShift.objects.get()
        self.assertEqual(shift.end_at.astimezone(ROME), dt(2026, 12, 8, 2))


class TemplateViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna")
        make_shift(self.company, self.anna, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 17))
        self.client.force_login(self.user)

    def post(self, name, body, client=None):
        return (client or self.client).post(
            reverse(f"scheduling:{name}"), json.dumps(body),
            content_type="application/json")

    def body(self, **overrides):
        data = {"name": "Feriale", "date": DAY.isoformat(),
                "location": self.location.pk}
        data.update(overrides)
        return data

    def test_save_and_delete(self):
        response = self.post("template-save", self.body())
        self.assertEqual(response.status_code, 200)
        templates = response.json()["templates"]
        self.assertEqual(templates[0]["slots"][0]["start"], 9.0)
        response = self.post("template-delete", {"id": templates[0]["id"]})
        self.assertEqual(response.json()["templates"], [])

    def test_conflict_then_replace(self):
        self.post("template-save", self.body())
        response = self.post("template-save", self.body())
        self.assertEqual(response.status_code, 409)
        response = self.post("template-save", self.body(replace=True))
        self.assertEqual(response.status_code, 200)

    def test_bad_requests(self):
        cases = [
            ("template-save", self.body(date="boh"), 400),
            ("template-save", self.body(location=99999), 404),
            ("template-save", self.body(location="1"), 404),
            ("template-save", self.body(name=""), 400),
            ("template-save", [], 400),
            ("template-delete", {"id": "x"}, 400),
            ("template-delete", {"id": True}, 400),
            ("template-delete", {"id": 99999}, 404),
        ]
        for name, body, status in cases:
            self.assertEqual(self.post(name, body).status_code, status,
                             (name, body))
        response = self.client.post(
            reverse("scheduling:template-save"), "non json",
            content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_cannot_use_another_companys_location_or_template(self):
        _, other = make_company("b@example.com", "Azienda B")
        foreign = other.owner.locations.get()
        self.assertEqual(
            self.post("template-save",
                      self.body(location=foreign.pk)).status_code, 404)
        self.post("template-save", self.body())
        other_user = other.owner.user
        client = Client()
        client.force_login(other_user)
        template_id = DayTemplate.objects.get().pk
        response = self.post("template-delete", {"id": template_id}, client)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(DayTemplate.objects.count(), 1)

    def test_login_post_and_csrf(self):
        url = reverse("scheduling:template-save")
        self.assertEqual(self.client.get(url).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(self.post("template-save", self.body(),
                                   client).status_code, 403)
        self.client.logout()
        self.assertEqual(self.post("template-save", self.body()).status_code,
                         302)

    def test_page_offers_the_templates(self):
        self.post("template-save", self.body())
        response = self.client.get(
            reverse("scheduling:day"), {"date": "2026-12-07"})
        self.assertContains(response, 'id="template-select"')
        self.assertEqual(
            response.context["plan"]["templates"][0]["name"], "Feriale")

    def test_scripts_are_versioned_so_browsers_do_not_use_old_copies(self):
        response = self.client.get(
            reverse("scheduling:day"), {"date": "2026-12-07"})
        self.assertRegex(response.content.decode(), r"day\.js\?v=\d+")
        self.assertRegex(response.content.decode(), r"timeline\.js\?v=\d+")
