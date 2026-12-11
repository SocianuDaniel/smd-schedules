from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from scheduling import services
from scheduling.models import ContractChange

from .helpers import dt, make_company, make_shift, make_staff

MONDAY = date(2026, 12, 28)


def change(company, person, start, end, hours="24", note=""):
    return ContractChange.objects.create(
        company=company, staff=person, start_date=start, end_date=end,
        weekly_hours=Decimal(hours), note=note,
    )


class ContractModelTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)

    def test_str_and_ordering(self):
        late = change(self.company, self.anna, date(2027, 3, 1),
                      date(2027, 3, 31))
        early = change(self.company, self.anna, date(2027, 1, 1),
                       date(2027, 1, 31))
        self.assertEqual(list(self.anna.contract_changes.all()),
                         [early, late])
        self.assertIn("01/01/2027", str(early))

    def test_end_before_start_is_rejected(self):
        item = ContractChange(
            company=self.company, staff=self.anna,
            start_date=date(2027, 2, 1), end_date=date(2027, 1, 1),
            weekly_hours=20)
        with self.assertRaises(ValidationError):
            item.full_clean()

    def test_overlap_is_rejected_but_adjacent_days_are_fine(self):
        change(self.company, self.anna, date(2027, 1, 1), date(2027, 1, 31))
        for start, end in [(date(2027, 1, 15), date(2027, 2, 15)),
                           (date(2026, 12, 1), date(2027, 1, 1)),
                           (date(2027, 1, 31), date(2027, 1, 31)),
                           (date(2026, 12, 1), date(2027, 3, 1))]:
            item = ContractChange(
                company=self.company, staff=self.anna, start_date=start,
                end_date=end, weekly_hours=20)
            with self.assertRaises(ValidationError, msg=(start, end)):
                item.full_clean()
        ok = ContractChange(
            company=self.company, staff=self.anna,
            start_date=date(2027, 2, 1), end_date=date(2027, 2, 28),
            weekly_hours=20)
        ok.full_clean()

    def test_another_person_can_have_the_same_period(self):
        luca = make_staff(self.company, "Luca")
        change(self.company, self.anna, date(2027, 1, 1), date(2027, 1, 31))
        change(self.company, luca, date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual(ContractChange.objects.count(), 2)

    def test_editing_itself_is_not_an_overlap(self):
        item = change(self.company, self.anna, date(2027, 1, 1),
                      date(2027, 1, 31))
        item.end_date = date(2027, 2, 5)
        item.full_clean()

    def test_hours_range_and_company(self):
        for hours in (-1, 81):
            item = ContractChange(
                company=self.company, staff=self.anna,
                start_date=date(2027, 1, 1), end_date=date(2027, 1, 2),
                weekly_hours=hours)
            with self.assertRaises(ValidationError):
                item.full_clean()
        _, other = make_company("b@example.com", "Azienda B")
        item = ContractChange(
            company=other, staff=self.anna, start_date=date(2027, 1, 1),
            end_date=date(2027, 1, 2), weekly_hours=20)
        with self.assertRaises(ValidationError):
            item.full_clean()


class WeekContractTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        self.luca = make_staff(self.company, "Luca")
        change(self.company, self.anna, date(2026, 12, 7), date(2026, 12, 31),
               hours="24", note="part-time temporaneo")
        # 30 ore nella settimana di lunedi' 7/12
        for day in (7, 8, 9):
            make_shift(self.company, self.anna, dt(2026, 12, day, 9),
                       dt(2026, 12, day, 19))

    def row(self, monday, person):
        grid = services.week_grid(self.company, monday)
        return [r for r in grid["rows"] if r["staff"] == person][0]

    def test_variation_replaces_the_base_hours_in_its_weeks(self):
        row = self.row(date(2026, 12, 7), self.anna)
        self.assertEqual(row["contract"], Decimal("24"))
        self.assertEqual(row["change"].note, "part-time temporaneo")
        self.assertTrue(row["over"])  # 30 > 24

    def test_after_the_end_the_base_contract_returns(self):
        row = self.row(date(2027, 1, 4), self.anna)
        self.assertEqual(row["contract"], Decimal("40"))
        self.assertIsNone(row["change"])
        self.assertFalse(row["over"])

    def test_week_uses_the_contract_in_force_on_monday(self):
        # La variazione finisce il 31/12 (giovedi'): la settimana che inizia
        # lunedi' 28/12 usa ancora le 24 ore; quella del 4/1 torna a 40.
        self.assertEqual(self.row(MONDAY, self.anna)["contract"], 24)
        self.assertEqual(self.row(date(2027, 1, 4), self.anna)["contract"], 40)
        # E la settimana prima dell'inizio usa le ore di base.
        self.assertEqual(self.row(date(2026, 11, 30), self.anna)["contract"],
                         40)

    def test_person_without_contract_hours_stays_without(self):
        row = self.row(date(2026, 12, 7), self.luca)
        self.assertIsNone(row["contract"])
        self.assertFalse(row["over"])

    def test_zero_hours_variation_counts(self):
        change(self.company, self.luca, date(2026, 12, 7),
               date(2026, 12, 13), hours="0")
        make_shift(self.company, self.luca, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 12))
        row = self.row(date(2026, 12, 7), self.luca)
        self.assertEqual(row["contract"], 0)
        self.assertTrue(row["over"])

    def test_staff_changes_current_and_upcoming(self):
        later = change(self.company, self.anna, date(2027, 3, 1),
                       date(2027, 3, 31), hours="30")
        past = change(self.company, self.luca, date(2026, 1, 1),
                      date(2026, 1, 31))
        result = {p.pk: (c, u) for p, c, u in services.staff_changes(
            self.company, [self.anna, self.luca], date(2026, 12, 15))}
        self.assertEqual(result[self.anna.pk][0].weekly_hours, 24)
        self.assertEqual(result[self.anna.pk][1], later)
        self.assertEqual(result[self.luca.pk], (None, None))
        self.assertIsNotNone(past)


class ContractViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        self.client.force_login(self.user)
        self.url = reverse("scheduling:staff-contracts", args=[self.anna.pk])

    def add(self, **overrides):
        data = {"start_date": "2027-01-01", "end_date": "2027-01-31",
                "weekly_hours": "24", "note": "ridotto"}
        data.update(overrides)
        return self.client.post(self.url, data, follow=True)

    def test_add_and_list(self):
        response = self.add()
        self.assertContains(response, "Variazione aggiunta")
        self.assertContains(response, "01/01/2027")
        self.assertEqual(ContractChange.objects.get().weekly_hours,
                         Decimal("24"))
        self.assertContains(self.client.get(self.url), "ridotto")

    def test_validation_errors_are_shown_and_nothing_is_saved(self):
        self.add()
        for bad in ({"end_date": "2026-12-01"},
                    {"start_date": "2027-01-15", "end_date": "2027-02-01"},
                    {"weekly_hours": ""}, {"weekly_hours": "99"},
                    {"start_date": "boh"}):
            self.add(**bad)
        self.assertEqual(ContractChange.objects.count(), 1)
        self.assertContains(
            self.add(start_date="2027-01-15", end_date="2027-02-01"),
            "Si sovrappone")

    def test_delete(self):
        self.add()
        item = ContractChange.objects.get()
        url = reverse("scheduling:contract-delete",
                      args=[self.anna.pk, item.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url, follow=True)
        self.assertContains(response, "Variazione eliminata")
        self.assertFalse(ContractChange.objects.exists())

    def test_staff_list_shows_current_and_upcoming(self):
        from django.utils import timezone
        today = timezone.now().astimezone(self.company.tz).date()
        change(self.company, self.anna, today, date(today.year + 1, 1, 31),
               hours="24")
        response = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(response, "variazione fino al")
        self.assertContains(response, "Variazioni ore")

    def test_week_marks_the_variation(self):
        change(self.company, self.anna, date(2026, 12, 7), date(2026, 12, 13),
               hours="24", note="ridotto")
        response = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        self.assertContains(response, "/ 24.0")
        self.assertContains(response, "Variazione dal 07/12/2026")

    def test_isolation_between_companies(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        other_change = change(other, stranger, date(2027, 1, 1),
                              date(2027, 1, 31))
        self.assertEqual(self.client.get(
            reverse("scheduling:staff-contracts", args=[stranger.pk])
        ).status_code, 404)
        # Ne' cancellare una variazione altrui, ne' usare il suo id con
        # la persona sbagliata.
        for person in (stranger, self.anna):
            url = reverse("scheduling:contract-delete",
                          args=[person.pk, other_change.pk])
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(ContractChange.objects.count(), 1)

    def test_login_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
