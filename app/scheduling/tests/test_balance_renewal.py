from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from scheduling import leave
from scheduling.models import LeaveBalance

from .helpers import make_company, make_staff

NOTICE = "saldi-nuovo-anno"


class BalanceRenewalTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.today = timezone.localdate(timezone=self.company.tz)
        self.year = self.today.year
        self.anna = make_staff(self.company, "Anna")
        self.client.force_login(self.user)
        self.dash = reverse("smd-dash:dash")
        self.url = reverse("scheduling:balances-renew")

    def balance(self, person, year, days=22, hours=32):
        return LeaveBalance.objects.create(
            company=person.company, staff=person, year=year,
            vacation_days=days, permission_hours=hours)

    def names(self, today=None):
        rows = leave.balances_to_renew(self.company, today or self.today)
        return [row.staff.first_name for row in rows]

    def test_notice_shows_and_copy_removes_it(self):
        self.balance(self.anna, self.year - 1)
        self.assertContains(self.client.get(self.dash), NOTICE)
        page = self.client.post(self.url, follow=True)
        self.assertContains(page, "per 1 persona")
        self.assertNotContains(page, NOTICE)
        new = LeaveBalance.objects.get(staff=self.anna, year=self.year)
        self.assertEqual((new.vacation_days, new.permission_hours),
                         (Decimal(22), Decimal(32)))

    def test_no_notice_for_who_does_not_use_balances(self):
        self.balance(make_staff(self.company, "Zero"), self.year - 1, 0, 0)
        self.balance(self.anna, self.year - 2)
        self.assertEqual(self.names(), [])
        self.assertNotContains(self.client.get(self.dash), NOTICE)

    def test_existing_balance_is_not_overwritten(self):
        luca = make_staff(self.company, "Luca")
        self.balance(self.anna, self.year - 1)
        self.balance(luca, self.year - 1)
        mine = self.balance(luca, self.year, days=5, hours=1)
        self.assertEqual(self.names(), ["Anna"])
        self.client.post(self.url)
        self.client.post(self.url)
        mine.refresh_from_db()
        self.assertEqual(mine.vacation_days, 5)
        self.assertEqual(
            LeaveBalance.objects.filter(year=self.year).count(), 2)

    def test_skips_inactive_and_former_staff(self):
        off = make_staff(self.company, "Off", is_active=False)
        gone = make_staff(self.company, "Ex",
                          end_date=self.today - timedelta(days=1))
        last_day = make_staff(self.company, "Ultimo", end_date=self.today)
        for person in (off, gone, last_day):
            self.balance(person, self.year - 1)
        self.assertEqual(self.names(), ["Ultimo"])

    def test_year_changes_on_first_of_january(self):
        self.balance(self.anna, 2026)
        self.assertEqual(self.names(date(2026, 12, 31)), [])
        self.assertEqual(self.names(date(2027, 1, 1)), ["Anna"])

    def test_other_companies_are_untouched(self):
        _, other = make_company("b@example.com", "Azienda B")
        self.balance(make_staff(other, "Bea"), self.year - 1)
        self.client.post(self.url)
        self.assertFalse(
            LeaveBalance.objects.filter(year=self.year).exists())

    def test_only_owner_and_only_post(self):
        self.balance(self.anna, self.year - 1)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.client.post(self.url)
        self.assertEqual(self.names(), ["Anna"])
