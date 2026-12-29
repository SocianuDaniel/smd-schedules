"""Avvisi sui riposi tra un turno e l'altro (11 h / 35 h)."""
from datetime import date

from django.test import TestCase

from scheduling import rest

from .helpers import dt, make_company, make_shift, make_staff

MON = date(2030, 3, 4)  # lunedi'


class RestTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)

    def shift(self, day, start, end):
        """Turno nel giorno `day` (marzo 2030); `end` oltre 24 = giorno dopo."""
        if end > 24:
            return make_shift(self.company, self.anna, dt(2030, 3, day, start),
                              dt(2030, 3, day + 1, end - 24))
        return make_shift(self.company, self.anna, dt(2030, 3, day, start),
                          dt(2030, 3, day, end))

    def found(self):
        return rest.violations(self.company, MON, date(2030, 3, 10))

    def test_enough_rest_between_consecutive_days(self):
        self.shift(4, 14, 22)  # fino alle 22
        self.shift(5, 9, 17)   # 11 h esatte
        self.assertEqual(self.found(), [])

    def test_less_than_11_hours_between_consecutive_days(self):
        self.shift(4, 14, 23)
        self.shift(5, 9, 17)   # 10 h
        [item] = self.found()
        self.assertEqual((item["hours"], item["required"]), (10.0, 11))
        self.assertIn("Anna", item["text"])

    def test_one_day_off_needs_35_hours(self):
        self.shift(4, 14, 22)
        self.shift(6, 9, 17)   # 35 h esatte
        self.assertEqual(self.found(), [])

    def test_one_day_off_with_less_than_35_hours(self):
        self.shift(4, 14, 23)
        self.shift(6, 9, 17)   # 34 h
        [item] = self.found()
        self.assertEqual((item["hours"], item["required"]), (34.0, 35))

    def test_two_days_off_is_never_a_problem(self):
        self.shift(4, 14, 23)
        self.shift(7, 7, 15)
        self.assertEqual(self.found(), [])

    def test_split_shift_in_the_same_day_is_fine(self):
        self.shift(4, 10, 14)
        self.shift(4, 18, 23)
        self.assertEqual(self.found(), [])

    def test_a_night_shift_counts_to_the_working_day(self):
        self.shift(4, 20, 27)  # finisce alle 03:00 del giorno 5
        self.shift(5, 12, 20)  # 9 h
        [item] = self.found()
        self.assertEqual(item["hours"], 9.0)

    def test_uses_last_end_and_first_start_of_each_day(self):
        self.shift(4, 10, 14)
        self.shift(4, 18, 23)
        self.shift(5, 9, 12)   # 10 h dopo le 23
        self.shift(5, 16, 20)
        self.assertEqual(len(self.found()), 1)

    def test_pair_across_the_week_boundary_is_reported(self):
        self.shift(10, 14, 23)  # domenica
        self.shift(11, 9, 17)   # lunedi' dopo
        self.assertEqual(len(self.found()), 1)
        self.assertEqual(len(rest.violations(
            self.company, date(2030, 3, 11), date(2030, 3, 17))), 1)

    def test_other_weeks_are_left_out(self):
        self.shift(4, 14, 23)
        self.shift(5, 9, 17)
        self.assertEqual(rest.violations(
            self.company, date(2030, 3, 18), date(2030, 3, 24)), [])

    def test_staff_filter(self):
        self.shift(4, 14, 23)
        self.shift(5, 9, 17)
        marta = make_staff(self.company, "Marta")
        self.assertEqual(rest.violations(
            self.company, MON, date(2030, 3, 10), staff=[marta]), [])


class RestViewTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        make_shift(self.company, self.anna, dt(2030, 3, 4, 14),
                   dt(2030, 3, 4, 23))
        make_shift(self.company, self.anna, dt(2030, 3, 5, 9),
                   dt(2030, 3, 5, 17))
        self.client.force_login(self.owner)

    def test_week_shows_the_warning(self):
        page = self.client.get("/schedule/", {"week": "2030-03-04"})
        self.assertContains(page, "Riposi troppo brevi")
        self.assertContains(page, "10.0 h di riposo")

    def test_week_without_problems_has_no_warning(self):
        page = self.client.get("/schedule/", {"week": "2030-03-18"})
        self.assertNotContains(page, "Riposi troppo brevi")

    def test_saving_a_short_rest_warns_but_saves(self):
        response = self.client.post("/schedule/shift/add/", {
            "staff": self.anna.pk,
            "location": self.company.owner.locations.first().pk,
            "date": "2030-03-06", "start_time": "06:30",
            "end_time": "12:00",
        }, follow=True)
        self.assertContains(response, "Turno salvato.")
        self.assertContains(response, "di riposo tra il")
        self.assertEqual(self.anna.shifts.count(), 3)


class RestSettingsTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        make_shift(self.company, self.anna, dt(2030, 3, 4, 14),
                   dt(2030, 3, 4, 23))
        make_shift(self.company, self.anna, dt(2030, 3, 5, 9),
                   dt(2030, 3, 5, 17))  # 10 h di riposo
        self.client.force_login(self.owner)

    def found(self):
        self.company.refresh_from_db()
        return rest.violations(self.company, MON, date(2030, 3, 10))

    def test_defaults_are_11_and_35(self):
        self.assertEqual(
            (self.company.rest_daily_hours, self.company.rest_weekly_hours),
            (11, 35))
        self.assertTrue(self.company.rest_check)

    def test_lower_threshold_removes_the_warning(self):
        self.company.rest_daily_hours = 10
        self.company.save()
        self.assertEqual(self.found(), [])

    def test_higher_threshold_adds_warnings(self):
        self.company.rest_daily_hours = 12
        self.company.save()
        [item] = self.found()
        self.assertEqual(item["required"], 12)

    def test_check_can_be_switched_off(self):
        self.company.rest_check = False
        self.company.save()
        self.assertEqual(self.found(), [])
        page = self.client.get("/schedule/", {"week": "2030-03-04"})
        self.assertNotContains(page, "Riposi troppo brevi")

    def test_week_shows_the_company_thresholds(self):
        self.company.rest_daily_hours = 12
        self.company.rest_weekly_hours = 40
        self.company.save()
        page = self.client.get("/schedule/", {"week": "2030-03-04"})
        self.assertContains(page, "12 h tra giorni di lavoro consecutivi")
        self.assertContains(page, "40 h con un solo giorno")

    def settings_post(self, **extra):
        data = {"name": "Azienda", "rest_check": "on",
                "rest_daily_hours": 11, "rest_weekly_hours": 35,
                "stats_sunday_streak": 3, "stats_days_in_row": 7,
                "stats_overtime_week": "4.0", "stats_absence_min": 3,
                "stats_absence_times": "2.0"}
        data.update(extra)
        return self.client.post("/schedule/settings/", data)

    def test_owner_changes_the_thresholds_in_the_settings(self):
        self.assertContains(self.client.get("/schedule/settings/"),
                            "Riposi tra un turno e l")
        self.settings_post(rest_daily_hours=9, rest_weekly_hours=30)
        self.company.refresh_from_db()
        self.assertEqual(
            (self.company.rest_daily_hours, self.company.rest_weekly_hours),
            (9, 30))

    def test_weekly_cannot_be_shorter_than_daily(self):
        response = self.settings_post(rest_daily_hours=12,
                                      rest_weekly_hours=10)
        self.assertContains(response, "almeno uguale")
        self.company.refresh_from_db()
        self.assertEqual(self.company.rest_daily_hours, 11)
