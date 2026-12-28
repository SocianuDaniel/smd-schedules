from django.test import TestCase
from django.urls import reverse

from .helpers import (
    dt, make_company, make_contract, make_shift, make_staff,
)


class WeekPrintOptionsTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")
        self.client.force_login(self.owner)

    def page(self):
        return self.client.get(reverse("scheduling:week"))

    def test_print_toggles_are_present(self):
        page = self.page()
        self.assertContains(page, 'data-print-toggle="no-hours"')
        self.assertContains(page, 'data-print-toggle="no-overtime"')
        self.assertContains(page, 'id="week-wrap"')
        self.assertContains(page, "Nella stampa:")

    def test_both_options_checked_by_default(self):
        page = self.page().content.decode()
        for name in ("no-hours", "no-overtime"):
            tag = page.split(f'data-print-toggle="{name}"')[0].rsplit(
                "<input", 1)[1]
            self.assertIn("checked", tag)

    def test_hours_and_overtime_have_hideable_hooks(self):
        page = self.page().content.decode()
        self.assertIn("hours-col", page)
        self.assertIn("hours-val", page)
        self.assertIn("print-no-hours", page)       # regola CSS di stampa
        self.assertIn("print-no-overtime", page)

    def test_overtime_line_is_hideable(self):
        # 6 giorni da 9h su un contratto standard: c'e' straordinario
        from datetime import date, timedelta
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        make_contract(self.company, self.anna, 40)
        for i in range(6):
            day = monday + timedelta(days=i)
            make_shift(self.company, self.anna,
                       dt(day.year, day.month, day.day, 9),
                       dt(day.year, day.month, day.day, 18))
        page = self.page().content.decode()
        self.assertIn('class="small text-danger ot-line"', page)

    def test_script_handles_the_toggles(self):
        from django.contrib.staticfiles import finders
        path = finders.find("home/js/ui.js")
        with open(path, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("data-print-toggle", js.replace("dataset.printToggle",
                                                        "data-print-toggle"))
        self.assertIn("print-", js)
