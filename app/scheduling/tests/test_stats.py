from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from scheduling import stats
from scheduling.models import TimeOffRequest

from .helpers import ROME, make_company, make_shift, make_staff
from .test_swaps import Base, at


def sundays(count, today):
    """Le ultime `count` domeniche gia' passate (o oggi)."""
    last = today - timedelta(days=(today.weekday() + 1) % 7)
    return [last - timedelta(days=7 * i) for i in range(count)]


class StatsTests(Base):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate(timezone=ROME)
        self.client.force_login(self.owner)

    def shift_on(self, person, day, start=9, end=13):
        from datetime import datetime
        return make_shift(
            self.company, person,
            datetime(day.year, day.month, day.day, start, tzinfo=ROME),
            datetime(day.year, day.month, day.day, end, tzinfo=ROME),
        )

    def row(self, person, weeks=12):
        data = stats.staff_stats(self.company, self.today, weeks)
        return data, next(r for r in data["rows"] if r["staff"] == person)

    def test_sunday_streak_and_alert(self):
        for sunday in sundays(5, self.today):
            self.shift_on(self.anna, sunday)
        data, row = self.row(self.anna)
        self.assertEqual(row["sunday_streak"], 5)
        self.assertTrue(any(
            a["staff"] == self.anna and "domeniche" in a["text"]
            for a in data["alerts"]))

    def test_three_sundays_is_not_an_alert(self):
        for sunday in sundays(3, self.today):
            self.shift_on(self.anna, sunday)
        data, row = self.row(self.anna)
        self.assertEqual(row["sunday_streak"], 3)
        self.assertFalse(any("domeniche" in a["text"] for a in data["alerts"]))

    def test_free_sunday_breaks_streak(self):
        last = sundays(4, self.today)
        for sunday in (last[0], last[1], last[3]):  # manca la terza
            self.shift_on(self.anna, sunday)
        _, row = self.row(self.anna)
        self.assertEqual(row["sunday_streak"], 2)
        self.assertEqual(row["last_free_sunday"], last[2])

    def test_overtime_ranking(self):
        # Luca: 10 giorni da 8h su due settimane (contratto 40h): straordinari
        day = self.today - timedelta(days=self.today.weekday())  # lunedi'
        for week in (1, 2):
            for offset in range(6):
                self.shift_on(self.luca, day - timedelta(days=7 * week)
                              + timedelta(days=offset), 8, 18)
        data, row = self.row(self.luca)
        self.assertGreater(row["overtime"], 0)
        self.assertEqual(data["rank_overtime"][0]["name"], str(self.luca))
        _, quiet = self.row(self.anna)
        self.assertEqual(quiet["overtime"], 0)

    def test_days_in_a_row(self):
        for back in range(1, 9):
            self.shift_on(self.anna, self.today - timedelta(days=back))
        data, row = self.row(self.anna)
        self.assertEqual(row["days_in_a_row"], 8)
        self.assertTrue(any("giorni di fila" in a["text"]
                            for a in data["alerts"]))

    def test_absence_counts_and_outlier(self):
        for _ in range(4):
            TimeOffRequest.objects.create(
                company=self.company, staff=self.anna, kind="sick",
                start_date=self.today - timedelta(days=10),
                end_date=self.today - timedelta(days=9), status="approved")
        TimeOffRequest.objects.create(
            company=self.company, staff=self.luca, kind="sick",
            start_date=self.today - timedelta(days=20),
            end_date=self.today - timedelta(days=20), status="approved")
        TimeOffRequest.objects.create(
            company=self.company, staff=self.luca, kind="sick",
            start_date=self.today - timedelta(days=5),
            end_date=self.today - timedelta(days=5), status="cancelled")
        data, anna = self.row(self.anna)
        _, luca = self.row(self.luca)
        self.assertEqual(anna["sick"], {"requests": 4, "days": 8})
        self.assertEqual(luca["sick"], {"requests": 1, "days": 1})
        self.assertTrue(any(
            a["staff"] == self.anna and "malattia" in a["text"]
            for a in data["alerts"]))
        self.assertFalse(any(
            a["staff"] == self.luca for a in data["alerts"]))

    def test_everyone_asking_is_not_an_outlier(self):
        for person in (self.anna, self.luca):
            for _ in range(3):
                TimeOffRequest.objects.create(
                    company=self.company, staff=person, kind="off",
                    start_date=self.today - timedelta(days=3),
                    end_date=self.today - timedelta(days=3),
                    status="approved")
        data, _ = self.row(self.anna)
        self.assertEqual(data["alerts"], [])

    def test_bad_period_falls_back(self):
        self.assertEqual(stats.parse_weeks("7"), stats.DEFAULT_WEEKS)
        self.assertEqual(stats.parse_weeks("x"), stats.DEFAULT_WEEKS)
        self.assertEqual(stats.parse_weeks("26"), 26)


class StatsPageTests(Base):
    def test_owner_sees_page_and_periods(self):
        self.client.force_login(self.owner)
        url = reverse("scheduling:stats")
        page = self.client.get(url)
        self.assertContains(page, "Statistiche dipendenti")
        self.assertContains(page, "Anna")
        self.assertContains(page, "Nessun avviso")
        for weeks in (4, 8, 12, 26):
            self.assertEqual(
                self.client.get(url, {"weeks": weeks}).status_code, 200)
        self.assertContains(page, reverse("scheduling:stats"))  # menu

    def test_employee_cannot_open(self):
        self.client.force_login(self.anna_user)
        self.assertNotEqual(
            self.client.get(reverse("scheduling:stats")).status_code, 200)


class BalanceTests(Base):
    def test_empty_weeks_do_not_count_in_balance(self):
        today = timezone.localdate(timezone=ROME)
        from scheduling.models import WorkShift
        WorkShift.objects.all().delete()
        data = stats.staff_stats(self.company, today, 8)
        anna = next(r for r in data["rows"] if r["staff"] == self.anna)
        # nessun turno nelle ultime 8 settimane: nessun saldo da mostrare
        self.assertEqual(anna["contract_hours"], 0)
        self.assertEqual(anna["balance"], 0)
