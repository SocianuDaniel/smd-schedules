from datetime import date

from django.test import TestCase
from django.urls import reverse

from scheduling import dayplan, services
from scheduling.forms import ShiftForm
from scheduling.models import DayOff

from .helpers import dt, make_company, make_shift, make_staff

DAY = date(2026, 12, 7)  # lunedi'


class DayOffServiceTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)

    def test_set_and_clear(self):
        self.assertIsNone(
            services.set_day_off(self.company, self.anna, DAY, True))
        self.assertEqual(services.staff_off_on(self.company, DAY),
                         {self.anna.pk})
        # Ripetere non crea doppioni.
        services.set_day_off(self.company, self.anna, DAY, True)
        self.assertEqual(DayOff.objects.count(), 1)
        services.set_day_off(self.company, self.anna, DAY, False)
        self.assertEqual(DayOff.objects.count(), 0)

    def test_cannot_be_off_with_shifts_that_day(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 22),
                   dt(2026, 12, 8, 2))  # notte del lunedi'
        error = services.set_day_off(self.company, self.anna, DAY, True)
        self.assertIn("ha gia' dei turni", error)
        self.assertFalse(DayOff.objects.exists())

    def test_night_shift_of_the_day_before_does_not_block(self):
        make_shift(self.company, self.anna, dt(2026, 12, 6, 22),
                   dt(2026, 12, 7, 2))  # notte della domenica
        self.assertIsNone(
            services.set_day_off(self.company, self.anna, DAY, True))

    def test_inactive_staff_cannot_be_set_off(self):
        self.anna.is_active = False
        self.anna.save()
        self.assertIsNotNone(
            services.set_day_off(self.company, self.anna, DAY, True))

    def test_shift_on_an_off_day_is_rejected(self):
        services.set_day_off(self.company, self.anna, DAY, True)
        with self.assertRaises(Exception) as ctx:
            make_shift(self.company, self.anna, dt(2026, 12, 7, 10),
                       dt(2026, 12, 7, 14))
        self.assertIn("e' in off", str(ctx.exception))
        # Il turno di notte che inizia dopo le 06:00 e' sempre di quel giorno.
        with self.assertRaises(Exception):
            make_shift(self.company, self.anna, dt(2026, 12, 7, 22),
                       dt(2026, 12, 8, 2))
        # Ma 01:00 del 8 e' ancora la notte del 7: stesso giorno di lavoro.
        with self.assertRaises(Exception):
            make_shift(self.company, self.anna, dt(2026, 12, 8, 1),
                       dt(2026, 12, 8, 4))
        # Il giorno dopo e' libero.
        make_shift(self.company, self.anna, dt(2026, 12, 8, 10),
                   dt(2026, 12, 8, 14))

    def test_shift_form_shows_the_error(self):
        services.set_day_off(self.company, self.anna, DAY, True)
        form = ShiftForm(
            {"staff": self.anna.pk, "location": self.location.pk,
             "date": "2026-12-07", "start_time": "10:00",
             "end_time": "14:00"},
            company=self.company,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("e' in off", " ".join(form.non_field_errors()))

    def test_week_grid_marks_off_cells(self):
        services.set_day_off(self.company, self.anna, DAY, True)
        grid = services.week_grid(self.company, DAY)
        rows = {row["staff"].pk: row for row in grid["rows"]}
        self.assertTrue(rows[self.anna.pk]["cells"][0]["off"])
        self.assertFalse(rows[self.anna.pk]["cells"][1]["off"])
        self.assertFalse(rows[self.luca.pk]["cells"][0]["off"])

    def test_copy_week_skips_shifts_on_off_days(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 10),
                   dt(2026, 12, 7, 14))
        services.set_day_off(self.company, self.anna, date(2026, 12, 14), True)
        copied, skipped = services.copy_week(self.company, DAY)
        self.assertEqual((copied, skipped), (0, 1))


class DayOffPlanTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)
        services.set_day_off(self.company, self.anna, DAY, True)

    def test_off_people_are_not_loaded(self):
        data = dayplan.day_data(self.company, DAY, self.location)
        self.assertEqual([e["name"] for e in data["employees"]], ["Luca"])
        self.assertEqual(data["off"], ["Anna"])

    def test_other_days_are_unaffected(self):
        data = dayplan.day_data(self.company, date(2026, 12, 8), self.location)
        self.assertEqual(len(data["employees"]), 2)
        self.assertEqual(data["off"], [])

    def test_saving_a_person_who_is_off_is_rejected(self):
        body = {"date": DAY.isoformat(), "location": self.location.pk,
                "employees": [{"id": self.anna.pk, "deleted": [],
                               "shifts": [{"start": 10, "end": 14}]}]}
        with self.assertRaises(dayplan.PlanError) as ctx:
            dayplan.save_day(self.company, DAY, self.location, body)
        self.assertIn("in off", ctx.exception.errors[0])
        self.assertFalse(self.anna.shifts.exists())

    def test_day_page_lists_who_is_off(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse("scheduling:day"), {"date": "2026-12-07"})
        self.assertContains(response, "In off questo giorno")
        self.assertEqual(response.context["plan"]["off"], ["Anna"])


class DayOffViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.client.force_login(self.user)
        self.url = reverse("scheduling:day-off")

    def post(self, **data):
        base = {"staff": self.anna.pk, "date": "2026-12-07",
                "week": "2026-12-07", "action": "set"}
        base.update(data)
        return self.client.post(self.url, base, follow=True)

    def test_set_and_clear_from_the_week(self):
        response = self.post()
        self.assertTrue(DayOff.objects.filter(staff=self.anna).exists())
        self.assertContains(response, "OFF")
        self.post(action="clear")
        self.assertFalse(DayOff.objects.exists())

    def test_week_shows_off_button_only_without_shifts(self):
        make_shift(self.company, self.anna, dt(2026, 12, 8, 10),
                   dt(2026, 12, 8, 14))
        response = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        # 7 giorni, ma il martedi' ha un turno: 6 pulsanti "off".
        self.assertContains(response, 'value="set"', count=6)

    def test_error_is_shown_when_there_are_shifts(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 10),
                   dt(2026, 12, 7, 14))
        response = self.post()
        self.assertContains(response, "eliminali prima di mettere l")
        self.assertFalse(DayOff.objects.exists())

    def test_bad_input(self):
        for bad in ({"staff": "x"}, {"date": "boh"}, {"action": "zzz"},
                    {"staff": 99999}):
            self.post(**bad)
        self.assertFalse(DayOff.objects.exists())

    def test_get_not_allowed_and_login_required(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_cannot_touch_another_companys_staff(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        self.post(staff=stranger.pk)
        self.assertFalse(DayOff.objects.exists())
        services.set_day_off(other, stranger, DAY, True)
        self.post(staff=stranger.pk, action="clear")
        self.assertEqual(DayOff.objects.count(), 1)

    def test_csrf_is_enforced(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.url, {"staff": self.anna.pk,
                                          "date": "2026-12-07",
                                          "action": "set"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(DayOff.objects.exists())
