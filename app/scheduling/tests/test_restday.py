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
                      "day-hours-form", "task-default", "template-select"):
            self.assertContains(page, f'id="{ident}"')
        # "Aggiungi riga" non e' piu' nella barra: lo crea la timeline in fondo
        self.assertNotContains(page, 'id="day-add-row"')
