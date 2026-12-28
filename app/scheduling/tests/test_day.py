import json
from datetime import date

from django.test import TestCase
from django.urls import reverse

from scheduling import dayplan, services
from scheduling.models import DayHours, WorkShift

from .helpers import (
    ROME, add_location, dt, make_company, make_contract, make_shift,
    make_staff,
)

DAY = date(2026, 12, 7)  # lunedi'


def payload(company, location, *people, day=DAY):
    return {
        "date": day.isoformat(),
        "location": location.pk,
        "employees": [
            {"id": p[0].pk, "shifts": p[1], "deleted": p[2] if len(p) > 2 else []}
            for p in people
        ],
    }


class BusinessDayTests(TestCase):
    def test_early_morning_belongs_to_the_previous_day(self):
        self.assertEqual(
            services.business_day(dt(2026, 12, 8, 2), ROME), date(2026, 12, 7)
        )
        self.assertEqual(
            services.business_day(dt(2026, 12, 8, 6), ROME), date(2026, 12, 8)
        )

    def test_weekly_grid_puts_the_closing_shift_on_the_opening_day(self):
        _, company = make_company()
        mario = make_staff(company)
        make_shift(company, mario, dt(2026, 12, 8, 1), dt(2026, 12, 8, 5))
        row = services.week_grid(company, DAY)["rows"][0]
        self.assertEqual(len(row["cells"][0]["shifts"]), 1)  # lunedi'
        self.assertEqual(len(row["cells"][1]["shifts"]), 0)  # martedi'


class DayDataTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.mario = make_staff(self.company, weekly_hours=20)

    def test_shifts_are_hours_from_midnight(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 22), dt(2026, 12, 8, 2),
                   break_minutes=15)
        data = dayplan.day_data(self.company, DAY, self.location)
        shift = data["employees"][0]["shifts"][0]
        self.assertEqual(shift["start"], 22)
        self.assertEqual(shift["duration"], 4)
        self.assertEqual(shift["break_minutes"], 15)
        self.assertFalse(shift["locked"])
        self.assertEqual(data["startHour"], 6)

    def test_other_days_locations_and_inactive_staff_are_left_out(self):
        other = add_location(self.company)
        make_shift(self.company, self.mario, dt(2026, 12, 8, 9), dt(2026, 12, 8, 17))
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17),
                   location=other)
        ex = make_staff(self.company, "Ex", is_active=False)
        make_shift(self.company, ex, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        data = dayplan.day_data(self.company, DAY, self.location)
        self.assertEqual(
            [e["name"] for e in data["employees"]],
            ["Mario (gia' a %s)" % other.name],
        )
        self.assertEqual(data["employees"][0]["shifts"], [])

    def test_people_without_a_valid_contract_are_not_available(self):
        from scheduling.models import Contract
        none = make_staff(self.company, "Mai")
        old = make_staff(self.company, "Scaduto", weekly_hours=20)
        old.contracts.update(end_date=date(2026, 12, 6))  # finito ieri
        future = make_staff(self.company, "Futuro", weekly_hours=20)
        future.contracts.update(start_date=date(2026, 12, 8))
        data = dayplan.day_data(self.company, DAY, self.location)
        self.assertEqual([e["name"] for e in data["employees"]], ["Mario"])
        self.assertEqual(sorted(data["no_contract"]),
                         ["Futuro", "Mai", "Scaduto"])
        self.assertEqual(data["uncovered"], [])
        self.assertIsNone(Contract.objects.filter(staff=none).first())

    def test_contract_ending_today_and_variation_only_are_valid(self):
        last = make_staff(self.company, "Ultimo", weekly_hours=20)
        last.contracts.update(end_date=DAY)
        var = make_staff(self.company, "Solovar")
        make_contract(self.company, var, 10, DAY, DAY, kind="variation")
        data = dayplan.day_data(self.company, DAY, self.location)
        names = [e["name"] for e in data["employees"]]
        self.assertEqual(sorted(names), ["Mario", "Solovar", "Ultimo"])
        self.assertEqual(data["no_contract"], [])
        later = dayplan.day_data(self.company, date(2026, 12, 8),
                                 self.location)
        self.assertEqual(sorted(later["no_contract"]), ["Solovar", "Ultimo"])

    def test_someone_with_shifts_but_no_contract_stays_and_is_flagged(self):
        old = make_staff(self.company, "Scaduto", weekly_hours=20)
        old.contracts.update(end_date=date(2026, 12, 6))
        make_shift(self.company, old, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12))
        data = dayplan.day_data(self.company, DAY, self.location)
        by_name = {e["name"]: e for e in data["employees"]}
        self.assertTrue(by_name["Scaduto"]["no_contract"])
        self.assertFalse(by_name["Mario"]["no_contract"])
        self.assertEqual(data["uncovered"], ["Scaduto"])
        self.assertEqual(data["no_contract"], [])

    def test_day_page_warns_about_missing_contracts(self):
        user = self.company.owner.user
        self.client.force_login(user)
        make_staff(self.company, "Mai")
        page = self.client.get(reverse("scheduling:day"),
                               {"date": "2026-12-07"})
        self.assertContains(page, "Senza contratto valido questo giorno")
        self.assertContains(page, "Mai")

    def test_shift_running_past_the_window_is_locked(self):
        make_shift(self.company, self.mario, dt(2026, 12, 8, 4), dt(2026, 12, 8, 9))
        shift = dayplan.day_data(self.company, DAY, self.location)["employees"][0]["shifts"][0]
        self.assertTrue(shift["locked"])


class SaveDayTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.mario = make_staff(self.company)
        self.luca = make_staff(self.company, "Luca")

    def save(self, *people, **kwargs):
        """Salva e restituisce i dati aggiornati."""
        return dayplan.save_day(
            self.company, kwargs.get("day", DAY), self.location,
            payload(self.company, self.location, *people),
        )

    def test_creates_shifts_in_local_time(self):
        self.save((self.mario, [{"id": None, "start": 9, "end": 17.5}]))
        shift = WorkShift.objects.get()
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 7, 9))
        self.assertEqual(shift.end_at.astimezone(ROME), dt(2026, 12, 7, 17, 30))

    def test_night_shift_ends_the_next_morning(self):
        self.save((self.mario, [{"id": None, "start": 22, "end": 29.5}]))
        shift = WorkShift.objects.get()
        self.assertEqual(shift.end_at.astimezone(ROME), dt(2026, 12, 8, 5, 30))

    def test_early_hours_after_midnight_are_valid(self):
        self.save((self.mario, [{"id": None, "start": 25, "end": 27}]))
        shift = WorkShift.objects.get()
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 8, 1))

    def test_moving_a_shift_keeps_its_id_and_details(self):
        old = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17),
                         break_minutes=30, job_title="Cassa", note="chiave")
        data = self.save((self.mario, [{"id": old.pk, "start": 10, "end": 18}]))
        shift = WorkShift.objects.get()
        self.assertEqual(shift.pk, old.pk)
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 7, 10))
        self.assertEqual(
            (shift.break_minutes, shift.job_title, shift.note), (30, "Cassa", "chiave")
        )
        mario = next(e for e in data["employees"] if e["id"] == self.mario.pk)
        self.assertEqual(mario["shifts"][0]["id"], old.pk)

    def test_untouched_times_stay_exact(self):
        old = make_shift(self.company, self.mario, dt(2026, 12, 7, 9, 10), dt(2026, 12, 7, 17))
        self.save((self.mario, [{"id": old.pk, "start": 9.25, "end": 17}]))
        shift = WorkShift.objects.get()
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 7, 9, 10))

    def test_shift_can_move_into_the_place_of_another_that_moves_away(self):
        a = make_shift(self.company, self.mario, dt(2026, 12, 7, 8), dt(2026, 12, 7, 12))
        b = make_shift(self.company, self.mario, dt(2026, 12, 7, 13), dt(2026, 12, 7, 17))
        self.save((self.mario, [
            {"id": a.pk, "start": 13, "end": 17},
            {"id": b.pk, "start": 8, "end": 12},
        ]))
        self.assertEqual(WorkShift.objects.get(pk=a.pk).start_at.astimezone(ROME).hour, 13)
        self.assertEqual(WorkShift.objects.get(pk=b.pk).start_at.astimezone(ROME).hour, 8)

    def test_deleted_shifts_are_removed(self):
        old = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        self.save((self.mario, [], [old.pk]))
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_shifts_the_client_never_saw_are_not_deleted(self):
        # Qualcuno ha aggiunto un turno mentre la pagina era aperta.
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        with self.assertRaisesMessage(dayplan.PlanError, "cambiati"):
            self.save((self.mario, []))
        self.assertEqual(WorkShift.objects.count(), 1)

    def test_other_locations_and_days_are_untouched(self):
        self.company.two_locations_same_day = True
        self.company.save()
        other = add_location(self.company)
        elsewhere = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12),
                               location=other)
        next_day = make_shift(self.company, self.mario, dt(2026, 12, 8, 9), dt(2026, 12, 8, 12))
        self.save((self.mario, [{"id": None, "start": 14, "end": 18}]))
        self.assertTrue(WorkShift.objects.filter(pk=elsewhere.pk).exists())
        self.assertTrue(WorkShift.objects.filter(pk=next_day.pk).exists())

    def test_conflict_with_another_location_rolls_everything_back(self):
        other = add_location(self.company)
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12),
                   location=other)
        keep = make_shift(self.company, self.luca, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12))
        with self.assertRaisesMessage(dayplan.PlanError, "Mario"):
            self.save(
                (self.luca, [{"id": keep.pk, "start": 15, "end": 19}]),
                (self.mario, [{"id": None, "start": 10, "end": 14}]),
            )
        # Niente salvato, neanche la modifica di Luca che era valida.
        self.assertEqual(WorkShift.objects.get(pk=keep.pk).start_at.astimezone(ROME).hour, 9)
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_overlapping_rows_are_rejected(self):
        with self.assertRaises(dayplan.PlanError):
            self.save((self.mario, [
                {"id": None, "start": 9, "end": 13},
                {"id": None, "start": 12, "end": 16},
            ]))
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_locked_shifts_are_left_alone(self):
        late = make_shift(self.company, self.mario, dt(2026, 12, 8, 4), dt(2026, 12, 8, 9),
                          note="resta")
        self.save((self.mario, [
            {"id": late.pk, "locked": True},
            {"id": None, "start": 9, "end": 13},
        ]))
        late.refresh_from_db()
        self.assertEqual(late.note, "resta")
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_invalid_input_is_rejected(self):
        bad_rows = [
            {"id": None, "start": 9.1, "end": 17},           # non a quarti d'ora
            {"id": None, "start": 5, "end": 9},              # prima dell'inizio del giorno
            {"id": None, "start": 9, "end": 31},             # oltre la fine del giorno
            {"id": None, "start": 12, "end": 12},            # durata zero
            {"id": None, "start": 14, "end": 12},            # fine prima dell'inizio
            {"id": None, "start": "9", "end": 17},           # tipo sbagliato
            {"id": None, "start": True, "end": 17},
            {"id": None, "start": float("nan"), "end": 17},
            {"id": None, "start": 6, "end": 23},             # piu' di 16 ore
            "turno",
        ]
        for row in bad_rows:
            with self.assertRaises(dayplan.PlanError, msg=str(row)):
                self.save((self.mario, [row]))
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_at_most_six_shifts(self):
        rows = [{"id": None, "start": 6 + 2 * i, "end": 7 + 2 * i} for i in range(7)]
        with self.assertRaisesMessage(dayplan.PlanError, "al massimo 6"):
            self.save((self.mario, rows))

    def test_shortening_a_shift_below_its_break_drops_the_break(self):
        old = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17),
                         break_minutes=60)
        self.save((self.mario, [{"id": old.pk, "start": 9, "end": 9.5}]))
        self.assertEqual(WorkShift.objects.get().break_minutes, 0)

    def test_unknown_or_foreign_people_are_rejected(self):
        _, other = make_company("b@example.com", "B")
        stranger = make_staff(other, "Estraneo")
        for person_id in (stranger.pk, 999999, "x", None):
            body = {
                "date": DAY.isoformat(), "location": self.location.pk,
                "employees": [{"id": person_id, "shifts": []}],
            }
            with self.assertRaises(dayplan.PlanError, msg=str(person_id)):
                dayplan.save_day(self.company, DAY, self.location, body)

    def test_malformed_payloads(self):
        for body in ({}, {"employees": "x"}, {"employees": [1]}, {"employees": [{"id": self.mario.pk}]}):
            with self.assertRaises(dayplan.PlanError, msg=str(body)):
                dayplan.save_day(self.company, DAY, self.location, body)


class DayViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.mario = make_staff(self.company)
        self.client.force_login(self.user)

    def post(self, body, **extra):
        return self.client.post(
            reverse("scheduling:day-save"), json.dumps(body),
            content_type="application/json", **extra,
        )

    def body(self, shifts, **overrides):
        data = {
            "date": DAY.isoformat(), "location": self.location.pk,
            "employees": [{"id": self.mario.pk, "shifts": shifts, "deleted": []}],
        }
        data.update(overrides)
        return data

    def test_page_renders_with_the_data(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        response = self.client.get(reverse("scheduling:day") + "?date=2026-12-07")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "day-data")
        self.assertContains(response, "Mario")
        self.assertContains(response, "scheduling/js/timeline.js")

    def test_page_defaults_to_today_with_bad_input(self):
        for query in ("", "?date=boh", "?date=2026-13-45&location=abc"):
            response = self.client.get(reverse("scheduling:day") + query)
            self.assertEqual(response.status_code, 200, query)

    def test_location_menu_only_with_several_locations(self):
        response = self.client.get(reverse("scheduling:day"))
        self.assertNotContains(response, 'name="location"')
        add_location(self.company, "Seconda")
        response = self.client.get(reverse("scheduling:day"))
        self.assertContains(response, 'name="location"')

    def test_foreign_location_in_the_query_is_ignored(self):
        _, other = make_company("b@example.com", "B")
        foreign = other.owner.locations.get()
        response = self.client.get(
            reverse("scheduling:day") + f"?location={foreign.pk}"
        )
        self.assertEqual(response.context["location"], self.location)

    def test_save_returns_fresh_data(self):
        response = self.post(self.body([{"id": None, "start": 9, "end": 17}]))
        self.assertEqual(response.status_code, 200)
        shift = response.json()["employees"][0]["shifts"][0]
        self.assertEqual((shift["start"], shift["duration"]), (9, 8))
        self.assertTrue(shift["id"])

    def test_errors_come_back_as_json(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 12), confirm=False)
        response = self.post(self.body([]))
        self.assertEqual(response.status_code, 400)
        self.assertIn("cambiati", response.json()["errors"][0])

    def test_bad_requests(self):
        cases = [
            (self.client.post(reverse("scheduling:day-save"), "non json",
                              content_type="application/json"), 400),
            (self.post([1, 2]), 400),
            (self.post(self.body([], date="ieri")), 400),
            (self.post(self.body([], date=None)), 400),
            (self.post(self.body([], location=999999)), 404),
            (self.post(self.body([], location="1")), 404),
            (self.post(self.body([], location=[1])), 404),
        ]
        for response, status in cases:
            self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_save_needs_post_and_login(self):
        self.assertEqual(
            self.client.get(reverse("scheduling:day-save")).status_code, 405
        )
        self.client.logout()
        response = self.post(self.body([]))
        self.assertEqual(response.status_code, 302)

    def test_csrf_is_enforced(self):
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        response = strict.post(
            reverse("scheduling:day-save"), json.dumps(self.body([])),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_cannot_save_into_another_companys_location(self):
        _, other = make_company("b@example.com", "B")
        foreign = other.owner.locations.get()
        response = self.post(self.body([], location=foreign.pk))
        self.assertEqual(response.status_code, 404)

    def test_other_company_cannot_move_my_shifts(self):
        mine = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        user_b, other = make_company("b@example.com", "B")
        luca = make_staff(other, "Luca")
        self.client.force_login(user_b)
        body = {
            "date": DAY.isoformat(), "location": other.owner.locations.get().pk,
            "employees": [{"id": self.mario.pk, "shifts": [], "deleted": [mine.pk]}],
        }
        response = self.post(body)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(WorkShift.objects.filter(pk=mine.pk).exists())
        self.assertTrue(luca.pk)

    def test_week_view_links_to_the_day_editor(self):
        response = self.client.get(reverse("scheduling:week") + "?week=2026-12-07")
        self.assertContains(response, reverse("scheduling:day") + "?date=2026-12-07")


class ShiftFormBusinessDayTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.mario = make_staff(self.company)
        self.location = self.company.owner.locations.get()
        self.client.force_login(self.user)

    def test_start_before_six_counts_as_the_night_of_the_chosen_day(self):
        self.client.post(reverse("scheduling:shift-add"), {
            "staff": self.mario.pk, "location": self.location.pk,
            "date": "2026-12-07", "start_time": "02:00", "end_time": "05:00",
        })
        shift = WorkShift.objects.get()
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 8, 2))
        edit = self.client.get(reverse("scheduling:shift-edit", args=[shift.pk]))
        self.assertContains(edit, 'value="2026-12-07"')


class DayPrintTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20,
                               job_title="Cassa")
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)
        self.sara = make_staff(self.company, "Sara", weekly_hours=20)
        make_shift(self.company, self.luca, dt(2026, 12, 7, 22),
                   dt(2026, 12, 8, 2))
        make_shift(self.company, self.anna, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 17), break_minutes=30)
        services.set_day_off(self.company, self.sara, DAY, True)
        self.client.force_login(self.user)
        self.url = reverse("scheduling:day-print")

    def test_data_sorted_with_hours_and_bars(self):
        data = dayplan.print_data(self.company, DAY, self.location)
        self.assertEqual([r["name"] for r in data["rows"]],
                         ["Anna", "Luca"])
        anna, luca = data["rows"]
        self.assertEqual(anna["hours"], 7.5)
        self.assertEqual(anna["shifts"][0]["label"], "09:00–17:00")
        self.assertEqual(anna["shifts"][0]["break_minutes"], 30)
        self.assertEqual((anna["shifts"][0]["left"],
                          anna["shifts"][0]["width"]), (12.5, 33.33))
        self.assertEqual(luca["shifts"][0]["label"], "22:00–02:00")
        self.assertTrue(luca["shifts"][0]["next_day"])
        self.assertEqual(data["total_hours"], 11.5)
        self.assertEqual(data["off"], ["Sara"])
        self.assertEqual(len(data["hours_scale"]), 24)
        self.assertEqual(data["hours_scale"][0]["label"], "06")

    def test_page_renders(self):
        page = self.client.get(self.url, {"date": "2026-12-07"})
        self.assertContains(page, "09:00–17:00")
        self.assertContains(page, "pausa 30 min")
        self.assertContains(page, "22:00–02:00")
        self.assertContains(page, "Totale ore")
        self.assertContains(page, "Assenti / in off:</strong> Sara")
        self.assertContains(page, "data-print")
        self.assertContains(page, "mezz'ore")
        self.assertContains(page, "var(--hrs) * 4")  # quarti d'ora

    def test_empty_day(self):
        page = self.client.get(self.url, {"date": "2026-12-09"})
        self.assertContains(page, "Nessun turno salvato")

    def test_day_page_has_print_button_with_same_day_and_location(self):
        page = self.client.get(reverse("scheduling:day"),
                               {"date": "2026-12-07"})
        self.assertContains(page, 'id="day-print"')
        self.assertContains(page, "/day/print/?date=2026-12-07")

    def test_other_company_shifts_not_shown_and_login_required(self):
        other_owner, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo", weekly_hours=20)
        make_shift(other, stranger, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        page = self.client.get(self.url, {"date": "2026-12-07"})
        self.assertNotContains(page, "Estraneo")
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_bad_date_and_location_do_not_crash(self):
        page = self.client.get(self.url, {"date": "boh", "location": "999"})
        self.assertEqual(page.status_code, 200)


class DayHoursTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.location = self.company.owner.locations.get()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.client.force_login(self.user)
        self.url = reverse("scheduling:day-hours")

    def window(self, day=DAY):
        return dayplan.day_data(self.company, day, self.location)

    def post(self, **data):
        base = {"date": DAY.isoformat(), "open": "10", "close": "23"}
        base.update(data)
        return self.client.post(self.url, base, follow=True)

    def test_default_is_24_hours_from_6_to_6(self):
        data = self.window()
        self.assertEqual((data["startHour"], data["hours"]), (6, 24))
        self.assertTrue(data["window"]["default"])

    def test_custom_hours_shorten_the_timeline(self):
        self.assertContains(self.post(), "Orario del giorno salvato")
        data = self.window()
        self.assertEqual((data["startHour"], data["hours"]), (10, 13))
        self.assertFalse(data["window"]["default"])
        other_day = self.window(date(2026, 12, 8))
        self.assertEqual(other_day["hours"], 24)  # solo quel giorno

    def test_change_and_reset(self):
        self.post()
        self.post(open="12", close="20")
        self.assertEqual(self.window()["hours"], 8)
        self.assertEqual(DayHours.objects.count(), 1)
        self.assertContains(self.post(action="reset"), "ripristinato")
        self.assertEqual(self.window()["hours"], 24)
        self.assertFalse(DayHours.objects.exists())

    def test_closing_after_midnight(self):
        self.post(open="18", close="27")
        data = self.window()
        self.assertEqual((data["startHour"], data["hours"]), (18, 9))
        self.assertEqual(data["window"]["close_clock"],
                         "03:00 del giorno dopo")

    def test_invalid_values_are_refused(self):
        for bad in ({"open": "5"}, {"close": "31"}, {"open": "20", "close": "20"},
                    {"open": "22", "close": "10"}, {"open": "x"},
                    {"close": ""}):
            self.post(**bad)
        self.assertFalse(DayHours.objects.exists())

    def test_window_widens_to_show_existing_shifts(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 8),
                   dt(2026, 12, 7, 12))
        make_shift(self.company, self.anna, dt(2026, 12, 7, 21),
                   dt(2026, 12, 7, 23, 30))
        response = self.post()  # 10-23, ma ci sono turni dalle 8 alle 23:30
        self.assertContains(response, "ho allargato la timeline")
        data = self.window()
        self.assertEqual((data["startHour"], data["hours"]), (8, 16))
        self.assertTrue(data["window"]["expanded"])

    def test_window_does_not_shrink_below_default_start(self):
        make_shift(self.company, self.anna, dt(2026, 12, 7, 22),
                   dt(2026, 12, 8, 4))
        self.post(open="10", close="12")
        data = self.window()
        self.assertEqual((data["startHour"], data["hours"]), (10, 18))

    def test_page_shows_form_and_timeline_config(self):
        self.post()
        page = self.client.get(reverse("scheduling:day"),
                               {"date": "2026-12-07"})
        self.assertContains(page, 'id="day-hours-form"')
        self.assertContains(page, "personalizzato")
        self.assertContains(page, "Ripristina 24 ore")
        self.assertEqual(page.context["plan"]["hours"], 13)
        default = self.client.get(reverse("scheduling:day"),
                                  {"date": "2026-12-08"})
        self.assertContains(default, "24 ore, predefinito")
        self.assertNotContains(default, "Ripristina 24 ore")

    def test_print_follows_the_window(self):
        self.post()
        make_shift(self.company, self.anna, dt(2026, 12, 7, 12),
                   dt(2026, 12, 7, 16))
        data = dayplan.print_data(self.company, DAY, self.location)
        self.assertEqual(data["hours"], 13)
        self.assertEqual(len(data["hours_scale"]), 13)
        self.assertEqual(data["hours_scale"][0]["label"], "10")
        shift = data["rows"][0]["shifts"][0]
        self.assertEqual((shift["left"], shift["width"]), (15.38, 30.77))
        page = self.client.get(reverse("scheduling:day-print"),
                               {"date": "2026-12-07"})
        self.assertContains(page, "--hrs: 13")

    def test_saving_a_shift_in_the_window_works_and_window_stays(self):
        self.post(open="10", close="20")
        body = payload(self.company, self.location,
                       (self.anna, [{"start": 12, "end": 16}]))
        response = self.client.post(
            reverse("scheduling:day-save"), json.dumps(body),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["hours"], 10)

    def test_other_company_location_and_post_only_and_login(self):
        _, other = make_company("b@example.com", "B")
        foreign = other.owner.locations.get()
        self.post(location=foreign.pk)  # sede altrui: si usa la propria
        self.assertEqual(DayHours.objects.get().location, self.location)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {}).status_code, 302)

    def test_hours_are_per_location(self):
        second = add_location(self.company, "Seconda")
        self.post(location=self.location.pk)
        data = dayplan.day_data(self.company, DAY, second)
        self.assertEqual(data["hours"], 24)
