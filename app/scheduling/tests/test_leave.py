from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from scheduling import leave, services
from scheduling.models import (
    DayOff, LeaveBalance, ShiftToReassign, TimeOffRequest as Req, WorkShift,
)

from .helpers import dt, make_company, make_shift, make_staff

D = date


def make_request(company, person, kind=Req.VACATION, start=D(2026, 12, 21),
                 end=None, hours=None, status=Req.PENDING):
    return Req.objects.create(
        company=company, staff=person, kind=kind, start_date=start,
        end_date=end or start, hours=hours, status=status)


class RequestModelTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)

    def build(self, **kw):
        data = dict(company=self.company, staff=self.anna, kind=Req.VACATION,
                    start_date=D(2026, 12, 21), end_date=D(2026, 12, 23))
        data.update(kw)
        return Req(**data)

    def test_valid_and_labels(self):
        item = self.build()
        item.full_clean()
        self.assertEqual(item.kind_label, "Ferie")
        self.assertEqual(item.period, "21/12/2026–23/12/2026")
        self.assertEqual(self.build(end_date=D(2026, 12, 21)).period,
                         "21/12/2026")

    def test_dates(self):
        with self.assertRaises(ValidationError):
            self.build(end_date=D(2026, 12, 20)).full_clean()
        with self.assertRaises(ValidationError):
            self.build(end_date=D(2028, 1, 1)).full_clean()

    def test_permission_rules(self):
        base = dict(kind=Req.PERMISSION, end_date=D(2026, 12, 21))
        self.build(hours=2, **base).full_clean()
        self.build(hours=None, **base).full_clean()  # giorno intero
        for bad in (dict(hours=25),
                    dict(hours=2, end_date=D(2026, 12, 22))):
            with self.assertRaises(ValidationError, msg=bad):
                self.build(**{**base, **bad}).full_clean()

    def test_hours_only_for_permissions(self):
        with self.assertRaises(ValidationError):
            self.build(hours=3).full_clean()

    def test_overlap_between_open_requests(self):
        make_request(self.company, self.anna, start=D(2026, 12, 21),
                     end=D(2026, 12, 23))
        with self.assertRaises(ValidationError):
            self.build(start_date=D(2026, 12, 23),
                       end_date=D(2026, 12, 24)).full_clean()
        self.build(start_date=D(2026, 12, 24),
                   end_date=D(2026, 12, 24)).full_clean()
        with self.assertRaises(ValidationError):  # un permesso nelle ferie
            self.build(kind=Req.PERMISSION, hours=2,
                       start_date=D(2026, 12, 22),
                       end_date=D(2026, 12, 22)).full_clean()

    def test_closed_requests_do_not_block(self):
        for status in (Req.REJECTED, Req.CANCELLED):
            make_request(self.company, self.anna, status=status)
        self.build(start_date=D(2026, 12, 21)).full_clean()

    def test_two_permissions_same_day_and_editing_itself(self):
        one = make_request(self.company, self.anna, Req.PERMISSION,
                           hours=1)
        self.build(kind=Req.PERMISSION, hours=2,
                   start_date=D(2026, 12, 21),
                   end_date=D(2026, 12, 21)).full_clean()
        one.note = "x"
        one.full_clean()

    def test_company_must_match(self):
        _, other = make_company("b@example.com", "B")
        with self.assertRaises(ValidationError):
            self.build(company=other).full_clean()


class LeaveServiceTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        # Riposo la domenica.
        self.anna = make_staff(self.company, "Anna", weekly_hours=20,
                               rest_days="6")

    def balance(self, days=20, hours=10, year=2026):
        return LeaveBalance.objects.create(
            company=self.company, staff=self.anna, year=year,
            vacation_days=days, permission_hours=hours)

    def test_approve_vacation_creates_days_off(self):
        item = make_request(self.company, self.anna, start=D(2026, 12, 21),
                            end=D(2026, 12, 23))
        self.balance()
        self.assertEqual(leave.approve(item, "Buone ferie"), [])
        item.refresh_from_db()
        self.assertEqual(item.status, Req.APPROVED)
        self.assertEqual(item.decision_note, "Buone ferie")
        self.assertIsNotNone(item.decided_at)
        self.assertEqual(DayOff.objects.filter(request=item).count(), 3)
        # Chi e' in off non finisce nella pianificazione del giorno.
        self.assertIn(self.anna.pk,
                      services.staff_off_on(self.company, D(2026, 12, 22)))

    def test_sick_and_off_create_days_off_permission_does_not(self):
        sick = make_request(self.company, self.anna, Req.SICK,
                            start=D(2026, 12, 14), end=D(2026, 12, 15))
        perm = make_request(self.company, self.anna, Req.PERMISSION,
                            start=D(2026, 12, 18), hours=2)
        off = make_request(self.company, self.anna, Req.OFF,
                           start=D(2026, 12, 19))
        for item in (sick, perm, off):
            leave.approve(item)
        self.assertEqual(DayOff.objects.count(), 3)
        self.assertFalse(DayOff.objects.filter(request=perm).exists())

    def test_approve_only_once_and_only_pending(self):
        item = make_request(self.company, self.anna)
        self.assertIsNotNone(leave.approve(item))
        self.assertIsNone(leave.approve(item))
        self.assertFalse(leave.reject(item))
        done = make_request(self.company, self.anna, start=D(2027, 1, 12),
                            status=Req.REJECTED)
        self.assertIsNone(leave.approve(done))
        self.assertFalse(DayOff.objects.filter(request=done).exists())

    def test_reject_creates_nothing(self):
        item = make_request(self.company, self.anna)
        self.assertTrue(leave.reject(item, "Troppi assenti"))
        item.refresh_from_db()
        self.assertEqual(item.status, Req.REJECTED)
        self.assertFalse(DayOff.objects.exists())

    def test_cancel_removes_only_its_days_off(self):
        manual = DayOff.objects.create(
            company=self.company, staff=self.anna, date=D(2026, 12, 21))
        item = make_request(self.company, self.anna, start=D(2026, 12, 21),
                            end=D(2026, 12, 22))
        leave.approve(item)
        self.assertEqual(DayOff.objects.count(), 2)
        self.assertTrue(leave.cancel(item, "Cambio programma"))
        self.assertEqual(list(DayOff.objects.all()), [manual])
        self.assertFalse(leave.cancel(item))

    def test_vacation_days_skip_rest_days(self):
        # Da sabato 19 a lunedi' 21 dicembre: domenica e' riposo, conta 2.
        item = make_request(self.company, self.anna, start=D(2026, 12, 19),
                            end=D(2026, 12, 21))
        self.balance(days=5)
        leave.approve(item)
        info = leave.balance(self.anna, 2026)
        self.assertEqual(info["vacation_used"], 2)
        self.assertEqual(info["vacation_left"], 3)

    def test_balance_splits_a_request_across_years(self):
        make_request(self.company, self.anna, start=D(2026, 12, 29),
                     end=D(2027, 1, 2), status=Req.APPROVED)
        self.assertEqual(leave.balance(self.anna, 2026)["vacation_used"], 3)
        self.assertEqual(leave.balance(self.anna, 2027)["vacation_used"], 2)

    def test_permission_hours_and_pending(self):
        self.balance(hours=10)
        make_request(self.company, self.anna, Req.PERMISSION,
                     start=D(2026, 12, 18), hours=Decimal("3.5"),
                     status=Req.APPROVED)
        make_request(self.company, self.anna, Req.PERMISSION,
                     start=D(2026, 12, 19), hours=2)
        info = leave.balance(self.anna, 2026)
        self.assertEqual(info["hours_used"], Decimal("3.5"))
        self.assertEqual(info["hours_pending"], 2)
        self.assertEqual(info["hours_left"], Decimal("6.5"))

    def test_no_balance_set_means_zero(self):
        info = leave.balance(self.anna, 2026)
        self.assertFalse(info["set"])
        self.assertEqual(info["vacation_left"], 0)

    def test_warnings_for_missing_balance_and_shifts(self):
        make_shift(self.company, self.anna, dt(2026, 12, 22, 9),
                   dt(2026, 12, 22, 13))
        item = make_request(self.company, self.anna, start=D(2026, 12, 21),
                            end=D(2026, 12, 22))
        self.balance(days=1)
        texts = leave.approve(item)
        self.assertEqual(len(texts), 2)
        self.assertIn("1 turno", texts[0])
        self.assertIn("richiesti 2 giorni, ne restano 1", texts[1])
        perm = make_request(self.company, self.anna, Req.PERMISSION,
                            start=D(2026, 12, 28), hours=11)
        self.assertIn("richieste 11 ore, ne restano 10",
                      leave.warnings(perm)[0])

    def test_pending_count(self):
        make_request(self.company, self.anna)
        make_request(self.company, self.anna, start=D(2027, 1, 12),
                     status=Req.APPROVED)
        self.assertEqual(leave.pending_count(self.company), 1)


class EmployeeRequestViewTests(TestCase):
    def setUp(self):
        _, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.user = get_user_model().objects.create_user(
            email="anna@example.com", password="pass12345", is_active=True)
        self.anna.user = self.user
        self.anna.save()
        self.client.force_login(self.user)
        self.url = reverse("scheduling:my-request-new")

    def post(self, **data):
        base = {"kind": "vacation", "start_date": "2099-01-05",
                "end_date": "2099-01-09", "note": ""}
        base.update(data)
        return self.client.post(self.url, base, follow=True)

    def test_create_vacation(self):
        response = self.post()
        self.assertContains(response, "Richiesta inviata")
        item = Req.objects.get()
        self.assertEqual((item.staff, item.status, item.company),
                         (self.anna, Req.PENDING, self.company))
        self.assertEqual(item.end_date, D(2099, 1, 9))
        self.assertContains(response, "Ferie")
        self.assertContains(response, "In attesa")

    def test_end_date_defaults_to_start(self):
        self.post(end_date="")
        self.assertEqual(Req.objects.get().end_date, D(2099, 1, 5))

    def test_permission_hours_are_optional(self):
        self.post(kind="permission", end_date="", hours="")
        self.assertTrue(Req.objects.get().is_whole_day_permission)
        Req.objects.all().delete()
        self.post(kind="permission", end_date="", hours="2")
        self.assertEqual(Req.objects.get().hours, 2)

    def test_past_dates_only_for_sick(self):
        self.post(start_date="2020-01-01", end_date="2020-01-02")
        self.assertFalse(Req.objects.exists())
        self.post(kind="sick", start_date="2020-01-01",
                  end_date="2020-01-02")
        self.assertEqual(Req.objects.get().kind, Req.SICK)

    def test_bad_values(self):
        for bad in ({"kind": "boh"}, {"start_date": ""},
                    {"start_date": "x"}, {"end_date": "2098-01-01"}):
            self.post(**bad)
        self.assertFalse(Req.objects.exists())

    def test_cannot_send_staff_or_status_fields(self):
        other = make_staff(self.company, "Luca")
        self.post(staff=other.pk, status="approved", company=999)
        item = Req.objects.get()
        self.assertEqual((item.staff, item.status), (self.anna, Req.PENDING))

    def test_overlap_message(self):
        self.post()
        self.assertContains(self.post(start_date="2099-01-07"),
                            "Hai gia&#x27; una richiesta")
        self.assertEqual(Req.objects.count(), 1)

    def test_cancel_only_own_pending(self):
        mine = make_request(self.company, self.anna, start=D(2099, 2, 2))
        approved = make_request(self.company, self.anna,
                                start=D(2099, 3, 2), status=Req.APPROVED)
        luca = make_staff(self.company, "Luca")
        theirs = make_request(self.company, luca, start=D(2099, 2, 2))
        for item, code in ((approved, 404), (theirs, 404), (mine, 302)):
            url = reverse("scheduling:my-request-cancel", args=[item.pk])
            self.assertEqual(self.client.post(url).status_code, code)
        mine.refresh_from_db()
        approved.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual(
            (mine.status, approved.status, theirs.status),
            (Req.CANCELLED, Req.APPROVED, Req.PENDING))
        url = reverse("scheduling:my-request-cancel", args=[mine.pk])
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_me_shows_balance_and_only_own_requests(self):
        # La pagina mostra il saldo dell'anno in corso.
        year = timezone.localdate(timezone=self.company.tz).year
        LeaveBalance.objects.create(
            company=self.company, staff=self.anna, year=year,
            vacation_days=22, permission_hours=8)
        luca = make_staff(self.company, "Luca")
        make_request(self.company, luca, Req.SICK, start=D(2099, 1, 5))
        page = self.client.get(reverse("scheduling:me"), {
            "week": "2026-12-14"})
        self.assertNotContains(page, "Malattia")
        self.assertContains(page, ">22</strong> giorni")

    def test_approved_vacation_shows_on_my_week(self):
        item = make_request(self.company, self.anna, start=D(2026, 12, 16),
                            status=Req.PENDING)
        leave.approve(item)
        page = self.client.get(reverse("scheduling:me"), {
            "week": "2026-12-14"})
        self.assertContains(page, ">ferie<")

    def test_owner_pages_are_closed_to_employees(self):
        item = make_request(self.company, self.anna, start=D(2099, 2, 2))
        for url in (reverse("scheduling:requests"),
                    reverse("scheduling:staff-balance", args=[self.anna.pk])):
            self.assertEqual(self.client.get(url).status_code, 302)
        url = reverse("scheduling:request-decide", args=[item.pk])
        self.client.post(url, {"action": "approve"})
        item.refresh_from_db()
        self.assertEqual(item.status, Req.PENDING)

    def test_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {}).status_code, 403)


class OwnerRequestViewTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.client.force_login(self.owner)
        self.item = make_request(self.company, self.anna,
                                 start=D(2026, 12, 21), end=D(2026, 12, 22))

    def decide(self, action, item=None, **extra):
        item = item or self.item
        return self.client.post(
            reverse("scheduling:request-decide", args=[item.pk]),
            {"action": action, **extra}, follow=True)

    def test_list_filters_by_status(self):
        done = make_request(self.company, self.anna, start=D(2027, 3, 2),
                            status=Req.APPROVED)
        url = reverse("scheduling:requests")
        page = self.client.get(url)
        self.assertEqual(page.context["items"], [self.item])
        page = self.client.get(url, {"status": "approved"})
        self.assertEqual(page.context["items"], [done])
        page = self.client.get(url, {"status": "all"})
        self.assertEqual(len(page.context["items"]), 2)
        page = self.client.get(url, {"status": "boh"})
        self.assertEqual(len(page.context["items"]), 2)

    def test_pending_shows_warnings(self):
        page = self.client.get(reverse("scheduling:requests"))
        self.assertContains(page, "richiesti 2 giorni, ne restano 0")

    def test_approve_reject_cancel(self):
        response = self.decide("approve", note="ok")
        self.assertContains(response, "Approvata")
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, Req.APPROVED)
        self.assertEqual(DayOff.objects.count(), 2)
        self.assertContains(self.decide("approve"), "non e&#x27; piu&#x27; in")
        self.assertContains(self.decide("cancel"), "Annullata")
        self.assertFalse(DayOff.objects.exists())
        other = make_request(self.company, self.anna, start=D(2027, 2, 2))
        self.assertContains(self.decide("reject", other, note="no"),
                            "Rifiutata")
        other.refresh_from_db()
        self.assertEqual((other.status, other.decision_note),
                         (Req.REJECTED, "no"))

    def test_bad_action_and_get(self):
        self.assertContains(self.decide("boh"), "Azione non valida")
        url = reverse("scheduling:request-decide", args=[self.item.pk])
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_approval_shows_warnings(self):
        make_shift(self.company, self.anna, dt(2026, 12, 21, 9),
                   dt(2026, 12, 21, 12))
        response = self.decide("approve")
        self.assertContains(response, "URGENTE: cancellati 1 turno")
        self.assertFalse(WorkShift.objects.exists())

    def test_week_grid_labels_vacation(self):
        self.decide("approve")
        page = self.client.get(reverse("scheduling:week"),
                               {"week": "2026-12-21"})
        self.assertContains(page, ">FERIE<")

    def test_other_company_is_isolated(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        theirs = make_request(other, stranger, start=D(2026, 12, 21))
        self.assertEqual(self.decide("approve", theirs).status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, Req.PENDING)
        page = self.client.get(reverse("scheduling:requests"),
                               {"status": "all"})
        self.assertNotContains(page, "Estraneo")
        url = reverse("scheduling:staff-balance", args=[stranger.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_balance_page_saves_and_updates(self):
        url = reverse("scheduling:staff-balance", args=[self.anna.pk])
        response = self.client.post(f"{url}?year=2026", {
            "vacation_days": "22", "permission_hours": "8"}, follow=True)
        self.assertContains(response, "Saldi salvati")
        self.client.post(f"{url}?year=2026", {
            "vacation_days": "24", "permission_hours": "8"})
        row = LeaveBalance.objects.get()
        self.assertEqual((row.year, row.vacation_days), (2026, 24))
        self.client.post(f"{url}?year=2027", {
            "vacation_days": "10", "permission_hours": "0"})
        self.assertEqual(LeaveBalance.objects.count(), 2)
        page = self.client.get(url, {"year": "2026"})
        self.assertContains(page, "Ferie e permessi: Anna")
        self.assertEqual(page.context["balance"]["vacation_total"], 24)

    def test_balance_rejects_negative_and_bad_year(self):
        url = reverse("scheduling:staff-balance", args=[self.anna.pk])
        self.client.post(f"{url}?year=2026", {
            "vacation_days": "-1", "permission_hours": "8"})
        self.assertFalse(LeaveBalance.objects.exists())
        self.assertEqual(self.client.get(url, {"year": "x"}).status_code, 200)
        self.assertEqual(self.client.get(url, {"year": "99999"}).status_code,
                         200)

    def test_dashboard_counts_pending(self):
        page = self.client.get(reverse("smd-dash:dash"))
        self.assertEqual(page.context["stats"]["pending_requests"], 1)
        self.assertContains(page, "Richieste")


class ShiftsOnApprovalTests(TestCase):
    """Se c'e' gia' un turno: rifiuto = resta, approvazione = cancellato."""

    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)
        self.shift = make_shift(
            self.company, self.anna, dt(2026, 12, 22, 9),
            dt(2026, 12, 22, 17), break_minutes=30, job_title="Cassa")
        self.other_day = make_shift(
            self.company, self.anna, dt(2026, 12, 24, 9),
            dt(2026, 12, 24, 17))
        self.luca_shift = make_shift(
            self.company, self.luca, dt(2026, 12, 22, 9),
            dt(2026, 12, 22, 17))
        self.item = make_request(
            self.company, self.anna, start=D(2026, 12, 21),
            end=D(2026, 12, 23))
        self.client.force_login(self.owner)

    def decide(self, action, item=None):
        return self.client.post(
            reverse("scheduling:request-decide", args=[(item or self.item).pk]),
            {"action": action}, follow=True)

    def test_preview_warns_before_approving(self):
        page = self.client.get(reverse("scheduling:requests"))
        self.assertContains(page, "verranno cancellati")
        self.assertEqual(WorkShift.objects.count(), 3)

    def test_reject_keeps_the_shift(self):
        self.decide("reject")
        self.assertEqual(WorkShift.objects.count(), 3)
        self.assertFalse(ShiftToReassign.objects.exists())

    def test_approve_cancels_only_that_persons_shifts_in_the_days(self):
        response = self.decide("approve")
        self.assertContains(response, "URGENTE")
        self.assertEqual(
            set(WorkShift.objects.values_list("pk", flat=True)),
            {self.other_day.pk, self.luca_shift.pk})
        todo = ShiftToReassign.objects.get()
        self.assertEqual((todo.staff, todo.job_title, todo.break_minutes),
                         (self.anna, "Cassa", 30))
        self.assertEqual(todo.start_at, self.shift.start_at)
        self.assertEqual(todo.location, self.shift.location)
        self.assertEqual(todo.request, self.item)
        self.assertIsNone(todo.resolved_at)

    def test_permission_does_not_cancel_shifts(self):
        perm = make_request(self.company, self.anna, Req.PERMISSION,
                            start=D(2026, 12, 24), hours=2)
        self.decide("approve", perm)
        self.assertEqual(WorkShift.objects.count(), 3)
        self.assertFalse(ShiftToReassign.objects.exists())

    def test_dashboard_and_week_show_the_alert_until_done(self):
        self.decide("approve")
        dash = self.client.get(reverse("smd-dash:dash"))
        self.assertContains(dash, "turni cancellati da riassegnare")
        self.assertContains(dash, "Anna")
        week = self.client.get(reverse("scheduling:week"),
                               {"week": "2026-12-21"})
        self.assertContains(week, "1 turno cancellato")
        todo = ShiftToReassign.objects.get()
        url = reverse("scheduling:reassign-done", args=[todo.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        todo.refresh_from_db()
        self.assertIsNotNone(todo.resolved_at)
        dash = self.client.get(reverse("smd-dash:dash"))
        self.assertNotContains(dash, "turni cancellati da riassegnare")

    def test_cancelling_the_request_keeps_the_alert(self):
        self.decide("approve")
        self.decide("cancel")
        self.assertEqual(ShiftToReassign.objects.count(), 1)
        self.assertEqual(WorkShift.objects.count(), 2)

    def test_done_is_post_only_and_company_scoped(self):
        self.decide("approve")
        todo = ShiftToReassign.objects.get()
        url = reverse("scheduling:reassign-done", args=[todo.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        other_owner, _ = make_company("b@example.com", "Azienda B")
        self.client.force_login(other_owner)
        self.assertEqual(self.client.post(url).status_code, 404)
        todo.refresh_from_db()
        self.assertIsNone(todo.resolved_at)

    def test_other_company_alerts_are_not_shown(self):
        other_owner, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        ShiftToReassign.objects.create(
            company=other, staff=stranger, start_at=dt(2026, 12, 22, 9),
            end_at=dt(2026, 12, 22, 12))
        dash = self.client.get(reverse("smd-dash:dash"))
        self.assertNotContains(dash, "Estraneo")


class ApprovedOffIsLockedTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.client.force_login(self.owner)

    def approved_off(self):
        item = make_request(self.company, self.anna, Req.OFF,
                            start=D(2026, 12, 22))
        leave.approve(item)
        return item

    def clear(self, day="2026-12-22"):
        return self.client.post(reverse("scheduling:day-off"), {
            "staff": self.anna.pk, "date": day, "week": "2026-12-21",
            "action": "clear"}, follow=True)

    def test_no_togli_button_for_approved_requests(self):
        self.approved_off()
        manual = DayOff.objects.create(
            company=self.company, staff=self.anna, date=D(2026, 12, 23))
        page = self.client.get(reverse("scheduling:week"),
                               {"week": "2026-12-21"})
        cells = page.context["grid"]["rows"][0]["cells"]
        self.assertTrue(cells[1]["off_locked"])
        self.assertFalse(cells[2]["off_locked"])
        self.assertContains(page, "annullando la richiesta")
        self.assertContains(page, 'title="Togli l\'off"', count=1)
        self.assertIsNotNone(manual)

    def test_server_refuses_to_clear_it(self):
        self.approved_off()
        response = self.clear()
        self.assertContains(response, "assenza approvata")
        self.assertEqual(DayOff.objects.count(), 1)

    def test_manual_off_can_still_be_cleared(self):
        DayOff.objects.create(
            company=self.company, staff=self.anna, date=D(2026, 12, 23))
        self.clear("2026-12-23")
        self.assertFalse(DayOff.objects.exists())

    def test_cancelling_the_request_frees_the_day(self):
        item = self.approved_off()
        leave.cancel(item)
        self.assertFalse(DayOff.objects.exists())
