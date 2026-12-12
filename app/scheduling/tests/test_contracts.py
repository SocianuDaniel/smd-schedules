from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from scheduling import services
from scheduling.models import ContractChange, StaffMember

from .helpers import dt, make_company, make_shift, make_staff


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

    def work(self, person, day, hours, start=9, month=12, year=2026):
        make_shift(self.company, person, dt(year, month, day, start),
                   dt(year, month, day, start + hours))

    def grid_row(self, monday, person):
        grid = services.week_grid(self.company, monday)
        return [r for r in grid["rows"] if r["staff"] == person][0]

    def overtime(self, row):
        return [c["overtime"] for c in row["cells"]]

    def test_variation_sets_the_daily_threshold_of_its_days(self):
        # 24 ore settimanali su 5 giorni: 4,8 ore al giorno.
        change(self.company, self.anna, date(2026, 12, 7),
               date(2026, 12, 31), hours="24", note="temporaneo")
        for day in (7, 8, 9):
            self.work(self.anna, day, 10)
        row = self.grid_row(date(2026, 12, 7), self.anna)
        self.assertEqual(self.overtime(row)[:3], [Decimal("5.2")] * 3)
        self.assertEqual(row["overtime"], Decimal("15.6"))
        self.assertEqual(row["contract"], Decimal("24.0"))
        self.assertEqual(row["change"].note, "temporaneo")
        self.assertTrue(row["over"])

    def test_after_the_end_the_base_contract_returns(self):
        change(self.company, self.anna, date(2026, 12, 7),
               date(2026, 12, 31), hours="24")
        self.work(self.anna, 4, 8, month=1, year=2027)
        row = self.grid_row(date(2027, 1, 4), self.anna)
        self.assertEqual(row["contract"], Decimal("40.0"))
        self.assertIsNone(row["change"])
        self.assertEqual(row["overtime"], Decimal("0.0"))  # 8 h = 40/5
        self.assertFalse(row["over"])

    def test_variation_ending_on_friday_stops_exactly_that_day(self):
        # Base 20 ore (4 al giorno); fino a venerdi' 30 ore (6 al giorno).
        person = make_staff(self.company, "Sara", weekly_hours=20)
        change(self.company, person, date(2026, 12, 14),
               date(2026, 12, 18), hours="30")
        self.work(person, 18, 6)  # venerdi': 6 ore, nella soglia
        self.work(person, 19, 6)  # sabato: soglia 4 -> 2 di straordinario
        row = self.grid_row(date(2026, 12, 14), person)
        self.assertEqual(self.overtime(row)[4], Decimal("0.0"))
        self.assertEqual(self.overtime(row)[5], Decimal("2.0"))
        self.assertEqual(row["overtime"], Decimal("2.0"))

    def test_an_underworked_day_does_not_compensate_another(self):
        person = make_staff(self.company, "Sara", weekly_hours=20)
        self.work(person, 7, 2)  # lunedi': 2 < 4
        self.work(person, 8, 6)  # martedi': 2 di straordinario
        row = self.grid_row(date(2026, 12, 7), person)
        self.assertEqual(self.overtime(row)[:2],
                         [Decimal("0.0"), Decimal("2.0")])
        self.assertEqual(row["overtime"], Decimal("2.0"))

    def test_rest_day_hours_are_all_overtime(self):
        # Riposo la domenica: 6 giorni lavorativi, 20/6 = 3h20 al giorno.
        person = make_staff(self.company, "Sara", weekly_hours=20,
                            rest_days="6")
        self.work(person, 13, 3)  # domenica: tutto straordinario
        self.work(person, 7, 4)   # lunedi': 4h - 3h20 = 40 minuti
        row = self.grid_row(date(2026, 12, 7), person)
        self.assertEqual(self.overtime(row)[6], Decimal("3.0"))
        self.assertEqual(self.overtime(row)[0], Decimal("0.7"))
        self.assertEqual(row["contract"], Decimal("20.0"))

    def test_two_rest_days_make_five_working_days(self):
        person = make_staff(self.company, "Sara", weekly_hours=20,
                            rest_days="5,6")
        self.assertEqual(person.working_days, 5)
        self.assertEqual(person.daily_hours(person.weekly_hours),
                         Decimal("4.0"))
        self.work(person, 7, 5)
        self.assertEqual(
            self.grid_row(date(2026, 12, 7), person)["overtime"],
            Decimal("1.0"))

    def test_no_rest_days_means_five_working_days(self):
        self.assertEqual(self.anna.working_days, 5)
        self.assertEqual(self.anna.daily_hours(self.anna.weekly_hours),
                         Decimal("8.0"))

    def test_breaks_are_not_worked_time(self):
        person = make_staff(self.company, "Sara", weekly_hours=20)
        make_shift(self.company, person, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 14), break_minutes=60)  # 4 ore nette
        row = self.grid_row(date(2026, 12, 7), person)
        self.assertEqual(row["overtime"], Decimal("0.0"))

    def test_night_shift_counts_on_the_day_it_starts(self):
        person = make_staff(self.company, "Sara", weekly_hours=20)
        make_shift(self.company, person, dt(2026, 12, 12, 22),
                   dt(2026, 12, 13, 3))  # sabato notte, 5 ore
        row = self.grid_row(date(2026, 12, 7), person)
        self.assertEqual(self.overtime(row)[5], Decimal("1.0"))
        self.assertEqual(self.overtime(row)[6], Decimal("0.0"))

    def test_person_without_contract_hours_has_no_overtime(self):
        self.work(self.luca, 7, 12)
        row = self.grid_row(date(2026, 12, 7), self.luca)
        self.assertIsNone(row["contract"])
        self.assertEqual(row["overtime"], Decimal("0.0"))
        self.assertFalse(row["over"])

    def test_zero_hours_variation_makes_everything_overtime(self):
        change(self.company, self.luca, date(2026, 12, 7),
               date(2026, 12, 13), hours="0")
        self.work(self.luca, 7, 3)
        row = self.grid_row(date(2026, 12, 7), self.luca)
        self.assertEqual(row["contract"], Decimal("0.0"))
        self.assertEqual(row["overtime"], Decimal("3.0"))
        self.assertTrue(row["over"])

    def test_rounding_thirds_does_not_invent_overtime(self):
        # 20 ore su 3 giorni lavorativi: 6h40 al giorno, esatte al minuto.
        person = make_staff(self.company, "Sara", weekly_hours=20,
                            rest_days="3,4,5,6")
        make_shift(self.company, person, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 15, 40))
        row = self.grid_row(date(2026, 12, 7), person)
        self.assertEqual(row["overtime"], Decimal("0.0"))

    def test_staff_changes_current_and_upcoming(self):
        change(self.company, self.anna, date(2026, 12, 7),
               date(2026, 12, 31), hours="24")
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


class RestDaysFormTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)

    def post(self, url, **overrides):
        data = {"first_name": "Anna", "last_name": "Rossi",
                "weekly_hours": "20", "is_active": "on"}
        data.update(overrides)
        return self.client.post(url, data, follow=True)

    def test_rest_days_are_saved_and_shown_again(self):
        self.post(reverse("scheduling:staff-add"), rest_days=["6", "5"])
        person = StaffMember.objects.get()
        self.assertEqual(person.rest_days, "5,6")
        self.assertEqual(person.rest_days_label, "Sab, Dom")
        page = self.client.get(
            reverse("scheduling:staff-edit", args=[person.pk]))
        self.assertContains(page, 'id="id_rest_days_5" checked')
        self.assertNotContains(page, 'id="id_rest_days_0" checked')
        self.assertContains(self.client.get(reverse("scheduling:staff-list")),
                            "Sab, Dom")

    def test_no_rest_days_and_invalid_values(self):
        self.post(reverse("scheduling:staff-add"))
        self.assertEqual(StaffMember.objects.get().rest_days, "")
        self.post(reverse("scheduling:staff-add"), first_name="Luca",
                  rest_days=["9"])
        self.assertEqual(StaffMember.objects.count(), 1)

    def test_all_seven_days_off_is_rejected(self):
        self.post(reverse("scheduling:staff-add"),
                  rest_days=[str(d) for d in range(7)])
        self.assertFalse(StaffMember.objects.exists())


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

    def test_week_shows_the_daily_overtime(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 19))  # 10 h su una soglia di 8
        response = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        self.assertContains(response, "+2.0h")
        self.assertContains(response, "straord. 2.0")

    def test_contracts_page_shows_the_daily_hours(self):
        change(self.company, self.anna, date(2027, 1, 1),
               date(2027, 1, 31), hours="30")
        response = self.client.get(self.url)
        self.assertContains(response, "6.0")  # 30 / 5
        self.assertContains(response, "8.0 al giorno")  # base 40 / 5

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
