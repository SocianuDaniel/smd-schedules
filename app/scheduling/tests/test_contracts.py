from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from scheduling import services
from scheduling.models import Contract, StaffMember

from .helpers import dt, make_company, make_contract, make_shift, make_staff

V = Contract.VARIATION


class ContractModelTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")

    def build(self, start, end=None, kind=Contract.CONTRACT, hours=20,
              rest_days=""):
        return Contract(
            company=self.company, staff=self.anna, kind=kind,
            start_date=start, end_date=end, weekly_hours=hours,
            rest_days=rest_days)

    def test_str_ordering_and_covers(self):
        late = make_contract(self.company, self.anna, 20, date(2027, 3, 1))
        early = make_contract(self.company, self.anna, 30, date(2026, 1, 1),
                              date(2026, 12, 31))
        self.assertEqual(list(self.anna.contracts.all()), [early, late])
        self.assertIn("senza fine", str(late))
        self.assertTrue(late.covers(date(2030, 1, 1)))
        self.assertFalse(late.covers(date(2027, 2, 28)))
        self.assertTrue(early.covers(date(2026, 12, 31)))
        self.assertFalse(early.covers(date(2027, 1, 1)))

    def test_contract_needs_a_start_date_but_not_an_end(self):
        self.build(date(2026, 1, 1)).full_clean()
        with self.assertRaises(ValidationError):
            self.build(None).full_clean()

    def test_variation_needs_both_dates(self):
        with self.assertRaises(ValidationError):
            self.build(date(2026, 1, 1), None, kind=V).full_clean()
        self.build(date(2026, 1, 1), date(2026, 1, 31), kind=V).full_clean()

    def test_end_before_start_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.build(date(2027, 2, 1), date(2027, 1, 1)).full_clean()

    def test_contracts_cannot_overlap_but_can_follow_each_other(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1),
                      date(2026, 6, 30))
        for start, end in [(date(2026, 6, 30), None),
                           (date(2026, 3, 1), date(2026, 4, 1)),
                           (date(2025, 1, 1), date(2026, 1, 1)),
                           (date(2025, 1, 1), None)]:
            with self.assertRaises(ValidationError, msg=(start, end)):
                self.build(start, end).full_clean()
        self.build(date(2026, 7, 1)).full_clean()  # il giorno dopo la fine
        self.build(date(2025, 1, 1), date(2025, 12, 31)).full_clean()

    def test_open_ended_contract_blocks_later_ones(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1))
        with self.assertRaises(ValidationError):
            self.build(date(2030, 1, 1)).full_clean()

    def test_variations_do_not_overlap_each_other_but_overlap_contracts(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1))
        make_contract(self.company, self.anna, 30, date(2026, 12, 1),
                      date(2026, 12, 31), kind=V)
        with self.assertRaises(ValidationError):
            self.build(date(2026, 12, 20), date(2027, 1, 10),
                       kind=V).full_clean()
        self.build(date(2027, 1, 1), date(2027, 1, 10), kind=V).full_clean()

    def test_editing_itself_is_not_an_overlap(self):
        item = make_contract(self.company, self.anna, 20, date(2026, 1, 1))
        item.end_date = date(2026, 12, 31)
        item.full_clean()

    def test_hours_rest_days_and_company(self):
        for hours in (-1, 81):
            with self.assertRaises(ValidationError):
                self.build(date(2026, 1, 1), hours=hours).full_clean()
        for rest in ("9", "1,1", "0,1,2,3,4,5,6", "a"):
            with self.assertRaises(ValidationError, msg=rest):
                self.build(date(2026, 1, 1), rest_days=rest).full_clean()
        _, other = make_company("b@example.com", "Azienda B")
        item = Contract(company=other, staff=self.anna,
                        start_date=date(2026, 1, 1), weekly_hours=20)
        with self.assertRaises(ValidationError):
            item.full_clean()

    def test_another_person_can_have_the_same_period(self):
        luca = make_staff(self.company, "Luca")
        make_contract(self.company, self.anna, 20, date(2026, 1, 1))
        make_contract(self.company, luca, 20, date(2026, 1, 1))
        self.assertEqual(Contract.objects.count(), 2)


class TermsTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")

    def terms(self, day):
        contracts = list(self.anna.contracts.all())
        return services.terms_for_day(contracts, day)

    def test_nothing_in_force(self):
        self.assertEqual(self.terms(date(2026, 1, 1)), (None, set(), None))

    def test_contract_only(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1),
                      rest_days="6")
        weekly, rest, variation = self.terms(date(2026, 5, 1))
        self.assertEqual((weekly, rest, variation), (20, {6}, None))
        self.assertEqual(self.terms(date(2025, 12, 31))[0], None)

    def test_variation_wins_and_ends_exactly(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1),
                      rest_days="6")
        var = make_contract(self.company, self.anna, 30, date(2026, 12, 14),
                            date(2026, 12, 18), kind=V)
        self.assertEqual(self.terms(date(2026, 12, 18))[0], 30)
        weekly, rest, found = self.terms(date(2026, 12, 18))
        self.assertEqual((rest, found), ({6}, var))  # riposo del contratto
        self.assertEqual(self.terms(date(2026, 12, 19))[0], 20)  # sabato

    def test_variation_can_change_the_rest_days(self):
        make_contract(self.company, self.anna, 20, date(2026, 1, 1),
                      rest_days="6")
        make_contract(self.company, self.anna, 20, date(2026, 12, 1),
                      date(2026, 12, 31), kind=V, rest_days="5")
        self.assertEqual(self.terms(date(2026, 12, 5))[1], {5})

    def test_variation_without_a_contract(self):
        make_contract(self.company, self.anna, 12, date(2026, 12, 1),
                      date(2026, 12, 31), kind=V)
        self.assertEqual(self.terms(date(2026, 12, 5)), (
            12, set(), self.anna.contracts.get()))


class WeeklyOvertimeTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()

    def worker(self, hours=20, **kwargs):
        return make_staff(self.company, "Sara", weekly_hours=hours, **kwargs)

    def work(self, person, day, hours, start=9, month=12, year=2026,
             break_minutes=0):
        make_shift(self.company, person, dt(year, month, day, start),
                   dt(year, month, day, start + hours),
                   break_minutes=break_minutes)

    def row(self, person, monday=date(2026, 12, 7)):
        grid = services.week_grid(self.company, monday)
        return [r for r in grid["rows"] if r["staff"] == person][0]

    def test_long_and_short_days_offset_each_other(self):
        # 5 + 3 + 4 + 4 + 4 = 20 ore su 20 di contratto: nessun straordinario
        person = self.worker()
        for day, hours in ((7, 5), (8, 3), (9, 4), (10, 4), (11, 4)):
            self.work(person, day, hours)
        row = self.row(person)
        self.assertEqual(row["hours"], Decimal("20.00"))
        self.assertEqual(row["contract"], Decimal("20.0"))
        self.assertEqual(row["overtime"], Decimal("0.0"))
        self.assertFalse(row["over"])

    def test_hours_beyond_the_weekly_contract_are_overtime(self):
        person = self.worker()
        for day, hours in ((7, 5), (8, 5), (9, 5), (10, 5), (11, 2)):
            self.work(person, day, hours)  # 22 ore
        row = self.row(person)
        self.assertEqual(row["overtime"], Decimal("2.0"))
        self.assertTrue(row["over"])

    def test_less_than_the_contract_is_not_overtime(self):
        person = self.worker()
        self.work(person, 7, 6)
        self.assertEqual(self.row(person)["overtime"], Decimal("0.0"))

    def test_breaks_are_not_worked_time(self):
        person = self.worker()
        for day in (7, 8, 9, 10):
            self.work(person, day, 6, break_minutes=60)  # 4 x 5 = 20 nette
        self.assertEqual(self.row(person)["overtime"], Decimal("0.0"))

    def test_variation_changes_the_contract_of_its_days_only(self):
        # Base 20; da lunedi' a venerdi' 30 ore; sabato torna 20.
        person = self.worker()
        make_contract(self.company, person, 30, date(2026, 12, 7),
                      date(2026, 12, 11), kind=V)
        for day in (7, 8, 9, 10, 11):
            self.work(person, day, 6)  # 30 ore
        row = self.row(person)
        # 5 giorni a 30/7 + 2 giorni a 20/7 = 27,1 ore: ~2,9 di straordinario
        self.assertEqual(row["contract"], Decimal("27.2"))
        self.assertEqual(row["overtime"], Decimal("2.8"))
        self.assertEqual(row["change"].weekly_hours, 30)

    def test_after_the_variation_the_contract_comes_back(self):
        person = self.worker()
        make_contract(self.company, person, 30, date(2026, 12, 7),
                      date(2026, 12, 11), kind=V)
        row = self.row(person, date(2026, 12, 14))
        self.assertEqual(row["contract"], Decimal("20.0"))
        self.assertIsNone(row["change"])

    def test_rest_day_hours_are_all_overtime(self):
        person = self.worker(rest_days="6")
        self.work(person, 13, 3)  # domenica: riposo
        for day in (7, 8, 9, 10):
            self.work(person, day, 4)  # 16 ore sulle 20 di contratto
        row = self.row(person)
        self.assertEqual(row["overtime"], Decimal("3.0"))
        self.assertTrue(row["cells"][6]["rest"])
        self.assertEqual(row["cells"][6]["rest_worked"], Decimal("3.0"))
        self.assertFalse(row["cells"][0]["rest"])

    def test_rest_day_does_not_fill_the_weekly_contract(self):
        person = self.worker(rest_days="6")
        self.work(person, 13, 4)
        for day in (7, 8, 9, 10, 11):
            self.work(person, day, 4)  # 20 ore: contratto pieno
        self.assertEqual(self.row(person)["overtime"], Decimal("4.0"))

    def test_a_rest_day_without_work_is_just_marked(self):
        person = self.worker(rest_days="5,6")
        row = self.row(person)
        self.assertTrue(row["cells"][5]["rest"])
        self.assertEqual(row["cells"][5]["rest_worked"], Decimal("0.0"))

    def test_no_contract_means_no_overtime_and_a_warning(self):
        person = make_staff(self.company, "Luca")
        self.work(person, 7, 12)
        row = self.row(person)
        self.assertIsNone(row["contract"])
        self.assertEqual(row["overtime"], Decimal("0.0"))
        self.assertTrue(row["no_contract"])
        self.assertTrue(row["cells"][0]["no_contract"])
        self.assertFalse(row["cells"][1]["no_contract"])

    def test_days_before_the_contract_start_are_not_counted(self):
        person = self.worker()
        person.contracts.all().delete()
        make_contract(self.company, person, 20, date(2026, 12, 9))
        self.work(person, 7, 8)   # prima del contratto
        self.work(person, 9, 4)
        row = self.row(person)
        self.assertTrue(row["cells"][0]["no_contract"])
        self.assertEqual(row["overtime"], Decimal("0.0"))
        # Contratto solo da mercoledi': 5 giorni su 7.
        self.assertEqual(row["contract"], Decimal("14.3"))

    def test_zero_hours_variation_makes_everything_overtime(self):
        person = self.worker()
        make_contract(self.company, person, 0, date(2026, 12, 7),
                      date(2026, 12, 13), kind=V)
        self.work(person, 7, 3)
        row = self.row(person)
        self.assertEqual(row["contract"], Decimal("0.0"))
        self.assertEqual(row["overtime"], Decimal("3.0"))

    def test_night_shift_counts_on_the_day_it_starts(self):
        person = self.worker(rest_days="6")
        make_shift(self.company, person, dt(2026, 12, 12, 22),
                   dt(2026, 12, 13, 3))  # sabato notte: lavorativo
        row = self.row(person)
        self.assertEqual(row["cells"][6]["rest_worked"], Decimal("0.0"))
        make_shift(self.company, person, dt(2026, 12, 13, 22),
                   dt(2026, 12, 14, 3))  # domenica notte: riposo
        row = self.row(person)
        self.assertEqual(row["cells"][6]["rest_worked"], Decimal("5.0"))

    def test_exact_minutes_do_not_invent_overtime(self):
        # 20 ore divise su 7 giorni non sono esatte: serve il totale.
        person = self.worker()
        make_shift(self.company, person, dt(2026, 12, 7, 8),
                   dt(2026, 12, 7, 18))
        make_shift(self.company, person, dt(2026, 12, 8, 8),
                   dt(2026, 12, 8, 18))
        self.assertEqual(self.row(person)["overtime"], Decimal("0.0"))


class StaffContractsListTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.today = date(2026, 12, 15)

    def listed(self, person):
        services.staff_contracts(self.company, [person], self.today)
        return person

    def test_current_next_and_expiry(self):
        person = make_staff(self.company, "Anna")
        make_contract(self.company, person, 20, date(2026, 1, 1),
                      date(2026, 12, 31))
        later = make_contract(self.company, person, 40, date(2027, 1, 1))
        var = make_contract(self.company, person, 30, date(2026, 12, 14),
                            date(2026, 12, 20), kind=V)
        nxt = make_contract(self.company, person, 10, date(2027, 2, 1),
                            date(2027, 2, 5), kind=V)
        self.listed(person)
        self.assertEqual(person.current_contract.weekly_hours, 20)
        self.assertEqual(person.next_contract, later)
        self.assertEqual(person.current_variation, var)
        self.assertEqual(person.next_variation, nxt)
        self.assertEqual(person.expires_in, 16)

    def test_not_expiring_soon(self):
        person = make_staff(self.company, "Anna")
        make_contract(self.company, person, 20, date(2026, 1, 1),
                      date(2027, 6, 30))
        self.assertIsNone(self.listed(person).expires_in)

    def test_future_contract_and_no_contract(self):
        person = make_staff(self.company, "Anna")
        future = make_contract(self.company, person, 20, date(2027, 1, 1))
        self.listed(person)
        self.assertIsNone(person.current_contract)
        self.assertEqual(person.next_contract, future)
        other = self.listed(make_staff(self.company, "Luca"))
        self.assertIsNone(other.current_contract)
        self.assertIsNone(other.next_contract)


class ContractViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")
        self.client.force_login(self.user)
        self.url = reverse("scheduling:staff-contracts", args=[self.anna.pk])

    def add(self, **overrides):
        data = {"kind": "contract", "start_date": "2026-01-01",
                "end_date": "", "weekly_hours": "20", "note": "iniziale"}
        data.update(overrides)
        return self.client.post(self.url, data, follow=True)

    def test_add_contract_and_variation(self):
        self.assertContains(self.add(rest_days=["6", "5"]), "Aggiunto")
        contract = Contract.objects.get()
        self.assertEqual(contract.rest_days, "5,6")
        self.assertIsNone(contract.end_date)
        self.add(kind="variation", start_date="2026-12-01",
                 end_date="2026-12-31", weekly_hours="30", note="")
        self.assertEqual(Contract.objects.filter(kind=V).count(), 1)
        page = self.client.get(self.url)
        self.assertContains(page, "senza fine")
        self.assertContains(page, "Sab, Dom")
        self.assertContains(page, "come il contratto")

    def test_validation_errors_leave_nothing_saved(self):
        for bad in ({"start_date": ""}, {"weekly_hours": ""},
                    {"weekly_hours": "99"}, {"start_date": "boh"},
                    {"kind": "variation", "end_date": ""},
                    {"end_date": "2025-01-01"}, {"rest_days": ["9"]}):
            self.add(**bad)
        self.assertFalse(Contract.objects.exists())

    def test_overlap_message(self):
        self.add()
        response = self.add(start_date="2026-06-01")
        self.assertContains(response, "Si sovrappone a un altro contratto")
        self.assertEqual(Contract.objects.count(), 1)

    def test_edit_prefills_and_saves(self):
        self.add(rest_days=["6"])
        contract = Contract.objects.get()
        url = reverse("scheduling:contract-edit",
                      args=[self.anna.pk, contract.pk])
        page = self.client.get(url)
        self.assertContains(page, 'value="2026-01-01"')
        self.assertContains(page, 'id="id_rest_days_6" checked')
        response = self.client.post(url, {
            "kind": "contract", "start_date": "2025-03-01",
            "end_date": "2026-12-31", "weekly_hours": "24",
            "rest_days": ["6"], "note": "corretto"}, follow=True)
        self.assertContains(response, "Modifiche salvate")
        contract.refresh_from_db()
        self.assertEqual(contract.start_date, date(2025, 3, 1))
        self.assertEqual(contract.weekly_hours, Decimal("24"))
        self.assertEqual(Contract.objects.count(), 1)

    def test_delete(self):
        self.add()
        contract = Contract.objects.get()
        url = reverse("scheduling:contract-delete",
                      args=[self.anna.pk, contract.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.post(url, follow=True), "Eliminato")
        self.assertFalse(Contract.objects.exists())

    def test_staff_list_shows_contract_expiry_and_missing_contract(self):
        make_contract(self.company, self.anna, 20, date(2020, 1, 1),
                      date(2099, 1, 1))
        luca = make_staff(self.company, "Luca")
        self.assertIsNotNone(luca)
        page = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(page, "nessun contratto")
        self.assertContains(page, "Contratti")

    def test_week_shows_contract_total_and_overtime(self):
        make_contract(self.company, self.anna, 20, date(2020, 1, 1))
        for day in (7, 8, 9):
            make_shift(self.company, self.anna, dt(2026, 12, day, 9),
                       dt(2026, 12, day, 17))  # 24 ore
        page = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        self.assertContains(page, "/ 20.0")
        self.assertContains(page, "straord. 4.0")

    def test_week_marks_variation_and_missing_contract(self):
        make_contract(self.company, self.anna, 20, date(2026, 12, 1))
        make_contract(self.company, self.anna, 24, date(2026, 12, 7),
                      date(2026, 12, 13), kind=V, note="ridotto")
        page = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        self.assertContains(page, "Variazione dal 07/12/2026")
        luca = make_staff(self.company, "Luca")
        make_shift(self.company, luca, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 12))
        page = self.client.get(
            reverse("scheduling:week"), {"week": "2026-12-07"})
        self.assertContains(page, "senza contratto")

    def test_staff_form_has_no_hours_fields(self):
        page = self.client.get(reverse("scheduling:staff-add"))
        self.assertNotContains(page, "weekly_hours")
        self.assertNotContains(page, "rest_days")

    def test_isolation_between_companies(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        theirs = make_contract(other, stranger, 20, date(2026, 1, 1))
        self.assertEqual(self.client.get(
            reverse("scheduling:staff-contracts", args=[stranger.pk])
        ).status_code, 404)
        for name in ("contract-edit", "contract-delete"):
            for person in (stranger, self.anna):
                url = reverse(f"scheduling:{name}",
                              args=[person.pk, theirs.pk])
                self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(Contract.objects.count(), 1)

    def test_login_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)


class StaffMemberTests(TestCase):
    def test_staff_has_no_contract_columns_any_more(self):
        fields = {f.name for f in StaffMember._meta.get_fields()}
        self.assertNotIn("weekly_hours", fields)
        self.assertNotIn("rest_days", fields)
