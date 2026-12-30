import json

from django.urls import reverse

from scheduling import publishing, swaps
from scheduling.models import DayConfirmation, ScheduleLog, WorkShift

from .helpers import make_shift
from .test_swaps import Base, at


class PublishBase(Base):
    def setUp(self):
        super().setUp()
        self.location = self.company.owner.locations.first()
        # turni di Anna in bozza: giorno a +9 e +10, non confermati
        self.draft = make_shift(
            self.company, self.anna, at(9, 10), at(9, 16), confirm=False)
        self.day = at(9, 10).date()

    def confirm(self, day=None):
        self.client.force_login(self.owner)
        return self.client.post(reverse("scheduling:day-confirm"), {
            "date": (day or self.day).isoformat()})

    def anna_week(self):
        self.client.force_login(self.anna_user)
        page = self.client.get(
            reverse("scheduling:me"), {"week": self.day.isoformat()})
        return page


class VisibilityTests(PublishBase):
    def test_draft_is_hidden_then_visible_then_hidden_again(self):
        self.assertNotContains(self.anna_week(), "10:00–16:00")
        self.confirm()
        self.assertContains(self.anna_week(), "10:00–16:00")
        self.client.force_login(self.owner)
        self.client.post(reverse("scheduling:day-reopen"),
                         {"date": self.day.isoformat()})
        self.assertNotContains(self.anna_week(), "10:00–16:00")

    def test_owner_always_sees_draft(self):
        self.client.force_login(self.owner)
        page = self.client.get(
            reverse("scheduling:week"), {"week": self.day.isoformat()})
        self.assertContains(page, "10:00")
        self.assertContains(page, "bozza")
        self.assertContains(page, "Conferma settimana")

    def test_swaps_only_offer_confirmed_shifts(self):
        found = [s.pk for s in swaps.future_shifts(self.anna)]
        self.assertIn(self.s_anna.pk, found)  # confermato da make_shift
        self.assertNotIn(self.draft.pk, found)
        self.confirm()
        found = [s.pk for s in swaps.future_shifts(self.anna)]
        self.assertIn(self.draft.pk, found)

    def test_team_page_hides_draft(self):
        self.company.staff_see_team = True
        self.company.save()
        self.client.force_login(self.luca_user)
        week = {"week": self.day.isoformat()}
        self.assertNotContains(
            self.client.get(reverse("scheduling:my-team"), week), "10:00–16:00")
        self.confirm()
        self.client.force_login(self.luca_user)
        self.assertContains(
            self.client.get(reverse("scheduling:my-team"), week), "10:00–16:00")


class LockTests(PublishBase):
    def payload(self):
        return {
            "date": self.day.isoformat(), "location": self.location.pk,
            "employees": [{"id": self.anna.pk, "deleted": [], "shifts": [{
                "id": self.draft.pk, "start": 11, "end": 17}]}],
        }

    def save(self):
        self.client.force_login(self.owner)
        return self.client.post(
            reverse("scheduling:day-save"), json.dumps(self.payload()),
            content_type="application/json")

    def test_day_save_blocked_when_confirmed(self):
        self.assertEqual(self.save().status_code, 200)
        self.confirm()
        response = self.save()
        self.assertEqual(response.status_code, 409)
        self.assertIn("confermati", response.json()["errors"][0])
        self.client.post(reverse("scheduling:day-reopen"),
                         {"date": self.day.isoformat()})
        self.assertEqual(self.save().status_code, 200)

    def test_shift_forms_blocked_when_confirmed(self):
        self.confirm()
        edit = reverse("scheduling:shift-edit", args=[self.draft.pk])
        response = self.client.post(edit, {
            "staff": self.anna.pk, "location": self.location.pk,
            "date": self.day.isoformat(), "start_time": "11:00",
            "end_time": "17:00", "break_minutes": "0"})
        self.assertContains(response, "confermati")
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.start_at.astimezone(
            self.company.tz).hour, 10)
        self.client.post(reverse("scheduling:shift-delete",
                                 args=[self.draft.pk]))
        self.assertTrue(WorkShift.objects.filter(pk=self.draft.pk).exists())
        create = self.client.post(reverse("scheduling:shift-add"), {
            "staff": self.luca.pk, "location": self.location.pk,
            "date": self.day.isoformat(), "start_time": "17:00",
            "end_time": "19:00", "break_minutes": "0"})
        self.assertContains(create, "confermati")

    def test_copy_week_blocked_on_confirmed_target(self):
        monday = self.day - __import__("datetime").timedelta(
            days=self.day.weekday())
        target = monday + __import__("datetime").timedelta(days=7)
        DayConfirmation.objects.create(
            company=self.company, location=self.location, date=target)
        self.client.force_login(self.owner)
        before = WorkShift.objects.count()
        self.client.post(reverse("scheduling:copy-week"),
                         {"week": monday.isoformat()})
        self.assertEqual(WorkShift.objects.count(), before)


class LogTests(PublishBase):
    def test_confirm_and_reopen_are_logged_with_user(self):
        self.confirm()
        self.client.post(reverse("scheduling:day-reopen"),
                         {"date": self.day.isoformat()})
        entries = list(ScheduleLog.objects.order_by("id"))
        self.assertEqual([e.action for e in entries], ["confirm", "reopen"])
        self.assertEqual(entries[0].user, self.owner)
        self.assertEqual(entries[0].user_label, self.owner.company_name)
        self.assertEqual(entries[0].date, self.day)

    def test_private_person_is_shown_with_first_and_last_name(self):
        self.owner.company_name = ""
        self.owner.first_name, self.owner.last_name = "Mario", "Rossi"
        self.owner.save()
        self.confirm()
        self.assertEqual(
            ScheduleLog.objects.get().user_label, "Mario Rossi")
        page = self.client.get(reverse("scheduling:schedule-log"))
        self.assertContains(page, "Mario Rossi")
        self.assertNotContains(page, self.owner.email)

    def test_email_is_used_only_when_no_name_is_filled(self):
        self.owner.company_name = ""
        self.owner.save()
        self.confirm()
        self.assertEqual(
            ScheduleLog.objects.get().user_label, self.owner.email)

    def test_day_page_says_who_confirmed_with_the_name(self):
        self.confirm()
        page = self.client.get(reverse("scheduling:day"),
                               {"date": self.day.isoformat()})
        self.assertContains(page, "confermati da")
        self.assertContains(page, self.owner.company_name)
        self.assertNotContains(page, self.owner.email)

    def test_repeated_confirm_is_logged_once(self):
        self.confirm()
        self.confirm()
        self.assertEqual(ScheduleLog.objects.count(), 1)

    def test_reopen_of_draft_is_not_logged(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("scheduling:day-reopen"),
                         {"date": self.day.isoformat()})
        self.assertEqual(ScheduleLog.objects.count(), 0)

    def test_week_confirm_and_log_page(self):
        self.client.force_login(self.owner)
        monday = self.day - __import__("datetime").timedelta(
            days=self.day.weekday())
        self.client.post(reverse("scheduling:week-confirm"),
                         {"week": monday.isoformat()})
        self.assertTrue(publishing.is_confirmed(
            self.company, self.location, self.day))
        page = self.client.get(reverse("scheduling:schedule-log"))
        self.assertContains(page, self.owner.company_name)
        self.assertNotContains(page, self.owner.email)
        self.assertContains(page, "conferma settimana")
        self.assertContains(page, "Confermata")

    def test_employee_cannot_confirm_or_read_log(self):
        self.client.force_login(self.anna_user)
        for name in ("day-confirm", "day-reopen", "week-confirm"):
            self.client.post(reverse("scheduling:" + name),
                             {"date": self.day.isoformat()})
        self.assertFalse(DayConfirmation.objects.filter(
            date=self.day).exists())
        self.assertNotEqual(self.client.get(
            reverse("scheduling:schedule-log")).status_code, 200)

    def test_day_page_shows_state_and_buttons(self):
        self.client.force_login(self.owner)
        url = reverse("scheduling:day")
        page = self.client.get(url, {"date": self.day.isoformat()})
        self.assertContains(page, 'id="day-confirm"')
        self.assertContains(page, "Bozza")
        self.confirm()
        page = self.client.get(url, {"date": self.day.isoformat()})
        self.assertContains(page, 'id="day-reopen"')
        self.assertContains(page, 'data-confirmed="1"')


class WeekButtonsTests(PublishBase):
    def monday(self):
        import datetime
        return self.day - datetime.timedelta(days=self.day.weekday())

    def test_confirm_week_keeps_confirmed_and_confirms_the_rest(self):
        import datetime
        other = self.day + datetime.timedelta(days=1)
        if other.weekday() == 0:  # resta nella stessa settimana
            other = self.day - datetime.timedelta(days=1)
        make_shift(self.company, self.luca,
                   at((other - self.day).days + 9, 9),
                   at((other - self.day).days + 9, 12), confirm=False)
        self.confirm(other)
        before = ScheduleLog.objects.count()
        self.client.post(reverse("scheduling:week-confirm"),
                         {"week": self.monday().isoformat()})
        self.assertTrue(publishing.is_confirmed(
            self.company, self.location, self.day))
        self.assertTrue(publishing.is_confirmed(
            self.company, self.location, other))
        # una sola nuova voce: il giorno gia' confermato non si ripete
        self.assertEqual(ScheduleLog.objects.count(), before + 1)

    def test_reopen_week_reopens_only_confirmed_days(self):
        self.confirm()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("scheduling:week"),
                               {"week": self.monday().isoformat()})
        self.assertContains(page, "Riapri settimana")
        self.client.post(reverse("scheduling:week-reopen"),
                         {"week": self.monday().isoformat()})
        self.assertFalse(publishing.is_confirmed(
            self.company, self.location, self.day))
        last = ScheduleLog.objects.first()
        self.assertEqual(last.action, "reopen")
        self.assertEqual(last.note, "riapertura settimana")
        self.assertEqual(last.user, self.owner)

    def test_draft_days_stay_drafts_when_reopening(self):
        # nessun giorno confermato in quella settimana: niente da riaprire
        DayConfirmation.objects.all().delete()
        self.client.force_login(self.owner)
        before = ScheduleLog.objects.count()
        self.client.post(reverse("scheduling:week-reopen"),
                         {"week": self.monday().isoformat()})
        self.assertEqual(ScheduleLog.objects.count(), before)
