"""Ore di assenza (malattia, ferie, permessi): si sommano alle lavorate."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from scheduling import leave, services
from scheduling.models import Contract, DayOff, TimeOffRequest as Req

from .helpers import (
    dt, make_company, make_contract, make_shift, make_staff,
)

MONDAY = date(2026, 12, 21)
REST = "5,6"  # sabato e domenica


def day(offset):
    return date(2026, 12, 21 + offset)


class AbsenceHoursTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(
            self.company, "Anna", weekly_hours=20, rest_days=REST
        )

    def request(self, kind, start, end=None, hours=None, approve=True):
        item = Req.objects.create(
            company=self.company, staff=self.anna, kind=kind,
            start_date=start, end_date=end or start, hours=hours,
        )
        if approve:
            leave.approve(item)
            item.refresh_from_db()
        return item

    def row(self):
        grid = services.week_grid(self.company, MONDAY)
        return next(r for r in grid["rows"] if r["staff"] == self.anna)

    def work(self, offset, hours, start_hour=9):
        return make_shift(
            self.company, self.anna, dt(2026, 12, 21 + offset, start_hour),
            dt(2026, 12, 21 + offset, start_hour + hours),
        )

    def test_default_hours_per_day(self):
        for weekly, expected in ((20, 4), (30, 6), (40, 8)):
            contract = Contract(weekly_hours=weekly, rest_days=REST)
            self.assertEqual(contract.daily_hours(), expected)

    def test_default_hours_use_variation_rest_days(self):
        contract = Contract(weekly_hours=24, rest_days="")
        self.assertEqual(contract.daily_hours({5, 6}), Decimal("4.8"))
        self.assertEqual(contract.daily_hours({4, 5, 6}), 6)

    def test_sick_day_counts_the_default_hours(self):
        self.request(Req.SICK, day(1))
        row = self.row()
        self.assertEqual(row["absence"], Decimal("4.0"))
        cell = row["cells"][1]
        self.assertEqual(cell["credit"], Decimal("4.0"))
        self.assertEqual(cell["credit_label"], "malattia")
        self.assertEqual(row["contract"], Decimal("20.0"))

    def test_absence_adds_to_worked_hours_for_overtime(self):
        self.request(Req.SICK, day(0))
        for offset in (1, 2, 3, 4):
            self.work(offset, 4)  # 16 ore + 4 di malattia = 20
        self.assertEqual(self.row()["overtime"], 0)
        self.work(4, 2, start_hour=15)  # 18 ore + 4 = 22
        self.assertEqual(self.row()["overtime"], Decimal("2.0"))

    def test_worked_without_absence_is_unchanged(self):
        for offset in (0, 1, 2, 3):
            self.work(offset, 6)  # 24 ore su 20
        row = self.row()
        self.assertEqual(row["absence"], 0)
        self.assertEqual(row["overtime"], Decimal("4.0"))

    def test_rest_day_gets_no_credit(self):
        self.request(Req.SICK, day(5), day(6))  # sabato e domenica
        self.assertEqual(self.row()["absence"], 0)

    def test_week_of_vacation_is_the_whole_contract(self):
        self.request(Req.VACATION, day(0), day(6))
        row = self.row()
        self.assertEqual(row["absence"], Decimal("20.0"))
        self.assertEqual(row["overtime"], 0)

    def test_pending_request_gives_no_credit(self):
        self.request(Req.SICK, day(1), approve=False)
        self.assertEqual(self.row()["absence"], 0)

    def test_hourly_permission_counts_the_hours(self):
        shift = self.work(2, 6)
        self.request(Req.PERMISSION, day(2), hours=Decimal("2"))
        row = self.row()
        self.assertEqual(row["absence"], Decimal("2.0"))
        self.assertEqual(row["hours"], Decimal("6.0"))
        shift.refresh_from_db()  # il turno resta
        self.assertFalse(DayOff.objects.exists())

    def test_whole_day_permission_without_shifts_counts_default(self):
        item = self.request(Req.PERMISSION, day(2))
        self.assertEqual(item.credit_hours, Decimal("4.0"))
        self.assertEqual(self.row()["absence"], Decimal("4.0"))
        self.assertTrue(DayOff.objects.filter(request=item).exists())

    def test_whole_day_permission_counts_scheduled_hours(self):
        self.work(2, 6)
        item = self.request(Req.PERMISSION, day(2))
        self.assertEqual(item.credit_hours, Decimal("6.0"))
        row = self.row()
        self.assertEqual(row["absence"], Decimal("6.0"))
        self.assertEqual(row["hours"], 0)  # il turno e' da riassegnare
        self.assertEqual(self.anna.shifts.count(), 0)

    def test_permission_balance_uses_the_counted_hours(self):
        self.work(2, 6)
        self.request(Req.PERMISSION, day(2))
        self.request(Req.PERMISSION, day(3), hours=Decimal("1.5"))
        _, hours = leave.usage(self.anna, 2026)
        self.assertEqual(hours, Decimal("7.5"))

    def test_pending_whole_day_permission_is_estimated(self):
        item = self.request(Req.PERMISSION, day(2), approve=False)
        self.assertEqual(leave.permission_hours(item), Decimal("4"))
        self.work(2, 5)
        self.assertEqual(leave.permission_hours(item), Decimal("5"))

    def test_absence_after_contract_end_is_ignored(self):
        other = make_staff(self.company, "Luca")
        make_contract(
            self.company, other, 40, rest_days=REST, end=day(1)
        )
        Req.objects.create(
            company=self.company, staff=other, kind=Req.SICK,
            start_date=day(0), end_date=day(4), status=Req.APPROVED,
        )
        grid = services.week_grid(self.company, MONDAY)
        row = next(r for r in grid["rows"] if r["staff"] == other)
        self.assertEqual(row["absence"], Decimal("16.0"))  # lun e mar

    def test_contracts_page_shows_hours_per_day(self):
        self.client.force_login(self.user)
        page = self.client.get(f"/schedule/staff/{self.anna.pk}/contracts/")
        self.assertContains(page, "Ore/giorno")
        self.assertContains(page, "<td>4.0</td>", html=True)
