from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from scheduling.models import DayOff, Notification, ShiftToReassign, \
    TimeOffRequest

from .helpers import PASSWORD, ROME, make_company, make_shift, make_staff

User = get_user_model()


def future(days=10):
    return timezone.localdate(timezone=ROME) + timedelta(days=days)


def at(day, hour):
    from datetime import datetime
    return datetime(day.year, day.month, day.day, hour, tzinfo=ROME)


class Base(TestCase):
    def post(self, url, data=None, **kw):
        """POST eseguendo i callback on_commit (qui le email partono)."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(url, data or {}, **kw)

    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.anna_user = User.objects.create_user(
            email="anna@example.com", password=PASSWORD, is_active=True)
        self.anna.user = self.anna_user
        self.anna.save()

    def notes(self, user):
        return Notification.objects.filter(user=user)


class RequestFlowTests(Base):
    def test_employee_request_notifies_owner_with_email(self):
        self.client.force_login(self.anna_user)
        day = future()
        self.post(reverse("scheduling:my-request-new"), {
            "kind": "vacation", "start_date": day.isoformat(),
            "end_date": day.isoformat(), "note": "mare"})
        item = self.notes(self.owner).get()
        self.assertEqual(item.kind, Notification.REQUEST)
        self.assertIn("Anna", item.title)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["a@example.com"])

    def test_approve_notifies_employee(self):
        item = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="vacation",
            start_date=future(), end_date=future())
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[item.pk]),
                         {"action": "approve", "note": "buone ferie"})
        note = self.notes(self.anna_user).get()
        self.assertEqual(note.kind, Notification.DECISION)
        self.assertIn("approvata", note.title)
        self.assertIn("buone ferie", note.body)
        self.assertEqual(mail.outbox[-1].to, ["anna@example.com"])

    def test_reject_and_owner_cancel_notify(self):
        a = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="off",
            start_date=future(), end_date=future())
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[a.pk]),
                         {"action": "reject"})
        self.assertIn("rifiutata", self.notes(self.anna_user).get().title)
        b = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="off",
            start_date=future(20), end_date=future(20))
        self.post(reverse("scheduling:request-decide", args=[b.pk]),
                         {"action": "approve"})
        self.post(reverse("scheduling:request-decide", args=[b.pk]),
                         {"action": "cancel"})
        self.assertEqual(self.notes(self.anna_user).count(), 3)

    def test_employee_cancel_does_not_notify_employee(self):
        item = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="off",
            start_date=future(), end_date=future())
        self.client.force_login(self.anna_user)
        self.post(reverse("scheduling:my-request-cancel",
                                 args=[item.pk]))
        self.assertEqual(self.notes(self.anna_user).count(), 0)

    def test_no_notification_without_account(self):
        luca = make_staff(self.company, "Luca", weekly_hours=10)
        item = TimeOffRequest.objects.create(
            company=self.company, staff=luca, kind="off",
            start_date=future(), end_date=future())
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[item.pk]),
                         {"action": "approve"})
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_invited_but_no_password_is_skipped(self):
        user = User.objects.create_user(email="l@example.com", is_active=True)
        luca = make_staff(self.company, "Luca", weekly_hours=10, user=user)
        item = TimeOffRequest.objects.create(
            company=self.company, staff=luca, kind="off",
            start_date=future(), end_date=future())
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[item.pk]),
                         {"action": "approve"})
        self.assertEqual(self.notes(user).count(), 0)

    def test_approval_mentions_removed_shifts(self):
        day = future()
        make_shift(self.company, self.anna, at(day, 9), at(day, 13))
        item = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="sick",
            start_date=day, end_date=day)
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[item.pk]),
                         {"action": "approve"})
        self.assertIn("turni", self.notes(self.anna_user).get().body)

    @override_settings(SITE_URL="https://orari.example.com")
    def test_email_has_absolute_link(self):
        item = TimeOffRequest.objects.create(
            company=self.company, staff=self.anna, kind="off",
            start_date=future(), end_date=future())
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:request-decide", args=[item.pk]),
                         {"action": "approve"})
        html = mail.outbox[-1].alternatives[0][0]
        self.assertIn("https://orari.example.com/schedule/me/", html)


class OwnerEntryTests(Base):
    url = None

    def setUp(self):
        super().setUp()
        self.url = reverse("scheduling:request-add")
        self.client.force_login(self.owner)

    def test_page_lists_only_own_staff(self):
        _, other = make_company("b@example.com", "B")
        make_staff(other, "Estraneo")
        page = self.client.get(self.url)
        self.assertContains(page, "Anna")
        self.assertNotContains(page, "Estraneo")

    def test_sick_in_the_past_is_approved_and_cancels_shifts(self):
        day = future(-2)
        make_shift(self.company, self.anna, at(day, 9), at(day, 13))
        resp = self.post(self.url, {
            "staff": self.anna.pk, "kind": "sick",
            "start_date": day.isoformat(), "end_date": "",
            "decision_note": "guarisci presto"})
        self.assertEqual(resp.status_code, 302)
        item = TimeOffRequest.objects.get()
        self.assertEqual(item.status, TimeOffRequest.APPROVED)
        self.assertEqual(item.end_date, day)
        self.assertTrue(DayOff.objects.filter(
            staff=self.anna, date=day, request=item).exists())
        self.assertEqual(ShiftToReassign.objects.count(), 1)
        note = self.notes(self.anna_user).get()
        self.assertIn("registrato", note.title)
        self.assertIn("guarisci presto", note.body)

    def test_other_company_staff_rejected(self):
        _, other = make_company("b@example.com", "B")
        stranger = make_staff(other, "Estraneo")
        resp = self.post(self.url, {
            "staff": stranger.pk, "kind": "sick",
            "start_date": future().isoformat()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(TimeOffRequest.objects.count(), 0)

    def test_permission_needs_hours(self):
        resp = self.post(self.url, {
            "staff": self.anna.pk, "kind": "permission",
            "start_date": future().isoformat()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(TimeOffRequest.objects.count(), 0)

    def test_overlapping_request_refused(self):
        day = future()
        data = {"staff": self.anna.pk, "kind": "sick",
                "start_date": day.isoformat()}
        self.post(self.url, data)
        self.post(self.url, data)
        self.assertEqual(TimeOffRequest.objects.count(), 1)

    def test_employee_cannot_use_it(self):
        self.client.force_login(self.anna_user)
        resp = self.post(self.url, {
            "staff": self.anna.pk, "kind": "sick",
            "start_date": future().isoformat()})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(TimeOffRequest.objects.count(), 0)


class ScheduleChangeTests(Base):
    def test_shift_create_notifies_once_per_week(self):
        self.client.force_login(self.owner)
        location = self.company.owner.locations.first()
        day = future()
        for hour in (8, 15):
            self.post(reverse("scheduling:shift-add"), {
                "staff": self.anna.pk, "location": location.pk,
                "date": day.isoformat(), "start_time": f"{hour:02d}:00",
                "end_time": f"{hour + 3:02d}:00"})
        from scheduling.models import WorkShift
        self.assertEqual(WorkShift.objects.count(), 2)
        self.assertEqual(self.notes(self.anna_user).count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_past_days_do_not_notify(self):
        from scheduling import notifications
        notifications.schedule_changed(self.company, self.anna, future(-3))
        self.assertEqual(Notification.objects.count(), 0)

    def test_delete_and_off_notify(self):
        day = future()
        shift = make_shift(self.company, self.anna, at(day, 9), at(day, 12))
        self.client.force_login(self.owner)
        self.post(reverse("scheduling:shift-delete", args=[shift.pk]))
        self.assertEqual(self.notes(self.anna_user).count(), 1)
        self.notes(self.anna_user).update(read_at=timezone.now())
        self.post(reverse("scheduling:day-off"), {
            "staff": self.anna.pk, "date": day.isoformat(), "action": "set"})
        self.assertEqual(self.notes(self.anna_user).filter(
            read_at__isnull=True).count(), 1)

    def test_day_save_notifies_changed_people_only(self):
        import json
        luca = make_staff(self.company, "Luca", weekly_hours=20)
        luca.user = User.objects.create_user(
            email="luca@example.com", password=PASSWORD, is_active=True)
        luca.save()
        day = future()
        saved = make_shift(self.company, luca, at(day, 9), at(day, 12))
        location = self.company.owner.locations.first()
        self.client.force_login(self.owner)
        payload = {
            "date": day.isoformat(), "location": location.pk,
            "employees": [
                {"id": luca.pk, "deleted": [], "shifts": [{
                    "id": saved.pk, "start": 9, "end": 12}]},
                {"id": self.anna.pk, "deleted": [], "shifts": [{
                    "start": 14, "end": 18}]},
            ],
        }
        resp = self.post(
            reverse("scheduling:day-save"), json.dumps(payload),
            content_type="application/json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self.notes(self.anna_user).count(), 1)
        self.assertEqual(self.notes(luca.user).count(), 0)


class BellTests(Base):
    def make(self, user, **kw):
        return Notification.objects.create(
            company=self.company, user=user, kind="request", title="T", **kw)

    def test_badge_counts_unread_only_for_me(self):
        self.make(self.anna_user)
        self.make(self.anna_user, read_at=timezone.now())
        self.make(self.owner)
        self.client.force_login(self.anna_user)
        page = self.client.get(reverse("scheduling:notifications"))
        self.assertEqual(page.context["unread_notifications"], 1)

    def test_go_marks_read_and_redirects(self):
        item = self.make(self.anna_user, url="/schedule/me/")
        self.client.force_login(self.anna_user)
        resp = self.client.get(reverse("scheduling:notification-go",
                                       args=[item.pk]))
        self.assertRedirects(resp, "/schedule/me/")
        item.refresh_from_db()
        self.assertIsNotNone(item.read_at)

    def test_go_refuses_external_url(self):
        item = self.make(self.anna_user, url="https://evil.example/")
        self.client.force_login(self.anna_user)
        resp = self.client.get(reverse("scheduling:notification-go",
                                       args=[item.pk]))
        self.assertRedirects(resp, reverse("scheduling:notifications"))

    def test_cannot_open_someone_elses(self):
        item = self.make(self.owner)
        self.client.force_login(self.anna_user)
        resp = self.client.get(reverse("scheduling:notification-go",
                                       args=[item.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_read_all(self):
        self.make(self.anna_user)
        self.make(self.owner)
        self.client.force_login(self.anna_user)
        self.post(reverse("scheduling:notifications-read-all"))
        self.assertEqual(self.notes(self.anna_user).filter(
            read_at__isnull=True).count(), 0)
        self.assertEqual(self.notes(self.owner).filter(
            read_at__isnull=True).count(), 1)

    def test_anonymous_is_redirected_to_login(self):
        resp = self.client.get(reverse("scheduling:notifications"))
        self.assertEqual(resp.status_code, 302)

    def test_menus_show_bell(self):
        self.make(self.owner)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("smd-dash:dash"))
        self.assertContains(page, reverse("scheduling:notifications"))
        self.client.force_login(self.anna_user)
        page = self.client.get(reverse("scheduling:me"))
        self.assertContains(page, reverse("scheduling:notifications"))
