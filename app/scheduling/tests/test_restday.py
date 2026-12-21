from datetime import date

from django.test import TestCase

from scheduling import dayplan

from .helpers import make_company, make_staff


class RestDayFlagTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.location = self.company.owner.locations.first()
        # Domenica (6) di riposo.
        self.anna = make_staff(self.company, "Anna", weekly_hours=40,
                               rest_days="6")

    def person(self, day):
        data = dayplan.day_data(self.company, day, self.location)
        return next(e for e in data["employees"] if e["id"] == self.anna.pk)

    def test_rest_day_is_flagged_but_still_listed(self):
        sunday = date(2030, 1, 6)
        self.assertEqual(sunday.weekday(), 6)
        person = self.person(sunday)
        self.assertTrue(person["rest_day"])
        self.assertIn("(riposo)", person["name"])

    def test_working_day_is_not_flagged(self):
        person = self.person(date(2030, 1, 7))  # lunedi'
        self.assertFalse(person["rest_day"])
        self.assertNotIn("riposo", person["name"])


class PlannerToolbarTests(TestCase):
    def test_toolbar_has_all_tools(self):
        from django.urls import reverse
        owner, company = make_company("b@example.com", "Azienda B")
        self.client.force_login(owner)
        page = self.client.get(reverse("scheduling:day"))
        for ident in ("day-save", "day-sort", "day-print", "day-clear",
                      "day-hours-form", "day-confirm", "template-select"):
            self.assertContains(page, f'id="{ident}"')
        # "Aggiungi riga" non e' piu' nella barra: lo crea la timeline in fondo
        self.assertNotContains(page, 'id="day-add-row"')
        self.assertNotContains(page, 'id="task-default"')


class DayOrderTests(TestCase):
    def test_rows_come_sorted_by_first_start(self):
        from .helpers import make_shift, dt
        _, company = make_company("c@example.com", "Azienda C")
        location = company.owner.locations.first()
        zoe = make_staff(company, "Zoe", weekly_hours=40)
        abel = make_staff(company, "Abel", weekly_hours=40)
        carla = make_staff(company, "Carla", weekly_hours=40)
        make_staff(company, "Dario", weekly_hours=40)  # senza turni
        make_shift(company, abel, dt(2030, 1, 8, 14), dt(2030, 1, 8, 20),
                   location=location)
        make_shift(company, zoe, dt(2030, 1, 8, 8), dt(2030, 1, 8, 12),
                   location=location)
        make_shift(company, carla, dt(2030, 1, 8, 8), dt(2030, 1, 8, 10),
                   location=location)
        data = dayplan.day_data(company, date(2030, 1, 8), location)
        self.assertEqual([e["name"] for e in data["employees"]],
                         ["Carla", "Zoe", "Abel", "Dario"])
