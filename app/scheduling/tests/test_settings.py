from django.core import mail
from django.test import TestCase
from django.urls import reverse

from scheduling import notifications, stats
from scheduling.models import Notification

from .helpers import make_company
from .test_notifications import Base as NotifyBase

BASE = {
    "name": "Burger Demo",
    "rest_check": "on", "rest_daily_hours": 11, "rest_weekly_hours": 35,
    "stats_sunday_streak": 3, "stats_days_in_row": 7,
    "stats_overtime_week": "4.0", "stats_absence_min": 3,
    "stats_absence_times": "2.0",
}


class SettingsPageTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.client.force_login(self.owner)
        self.url = reverse("scheduling:settings")

    def post(self, **extra):
        data = dict(BASE, **extra)
        return self.client.post(self.url, data)

    def test_page_and_menu_link(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Impostazioni")
        self.assertContains(page, "Soglie degli avvisi")
        self.assertContains(page, self.url)

    def test_save_everything(self):
        response = self.post(
            name="Nuovo nome", staff_see_team="on",
            stats_sunday_streak=5, stats_overtime_week="6.5")
        self.assertRedirects(response, self.url)
        self.company.refresh_from_db()
        self.assertEqual(self.company.name, "Nuovo nome")
        self.assertTrue(self.company.staff_see_team)
        # le caselle non spuntate valgono "no"
        self.assertFalse(self.company.email_staff_schedule)
        self.assertEqual(self.company.stats_sunday_streak, 5)
        self.assertEqual(float(self.company.stats_overtime_week), 6.5)

    def test_invalid_values_are_rejected(self):
        for field, value in (("stats_sunday_streak", 0),
                             ("stats_days_in_row", 99),
                             ("stats_absence_times", "0.5"),
                             ("name", " ")):
            response = self.post(**{field: value})
            self.assertEqual(response.status_code, 200, field)
        self.company.refresh_from_db()
        self.assertEqual(self.company.stats_sunday_streak, 3)

    def test_employee_cannot_open(self):
        self.client.logout()
        self.assertNotEqual(self.client.get(self.url).status_code, 200)

    def test_staff_list_links_to_settings(self):
        page = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(page, self.url)


class ThresholdTests(NotifyBase):
    def test_company_thresholds_drive_alerts(self):
        from datetime import timedelta
        from django.utils import timezone
        from .helpers import ROME, make_shift
        from datetime import datetime
        today = timezone.localdate(timezone=ROME)
        last = today - timedelta(days=(today.weekday() + 1) % 7)
        for i in range(3):
            day = last - timedelta(days=7 * i)
            make_shift(self.company, self.anna,
                       datetime(day.year, day.month, day.day, 9, tzinfo=ROME),
                       datetime(day.year, day.month, day.day, 13,
                                tzinfo=ROME))
        data = stats.staff_stats(self.company, today, 12)
        self.assertEqual(data["alerts"], [])       # soglia 3: non basta
        self.company.stats_sunday_streak = 2
        self.company.save()
        data = stats.staff_stats(self.company, today, 12)
        self.assertEqual(len(data["alerts"]), 1)   # soglia 2: avviso
        self.assertEqual(data["limits"]["sunday"], 2)


class EmailPreferenceTests(NotifyBase):
    def send(self, kind):
        notifications.notify(
            self.anna_user, self.company, kind, "Prova", "corpo", "/")
        from django.db import transaction  # noqa: F401

    def sent(self, kind):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.send(kind)
        return len(mail.outbox)

    def test_default_sends_everything(self):
        for kind in (Notification.SCHEDULE, Notification.DECISION,
                     Notification.REQUEST):
            self.assertEqual(self.sent(kind), 1, kind)

    def test_owner_can_turn_off_schedule_and_decision_emails(self):
        self.company.email_staff_schedule = False
        self.company.email_staff_decisions = False
        self.company.save()
        self.assertEqual(self.sent(Notification.SCHEDULE), 0)
        self.assertEqual(self.sent(Notification.DECISION), 0)
        self.assertEqual(self.sent(Notification.REQUEST), 1)
        # l'avviso in app c'e' comunque
        self.assertTrue(Notification.objects.filter(
            user=self.anna_user, kind=Notification.SCHEDULE).exists())

    def test_employee_can_turn_all_off_from_profile(self):
        self.client.force_login(self.anna_user)
        url = reverse("scheduling:my-profile")
        page = self.client.get(url)
        self.assertContains(page, 'name="email_notifications"')
        data = {"first_name": "Anna", "last_name": "Rossi"}
        self.client.post(url, data)  # casella non spuntata
        self.anna.refresh_from_db()
        self.assertFalse(self.anna.email_notifications)
        self.assertEqual(self.sent(Notification.REQUEST), 0)
        self.client.post(url, dict(data, email_notifications="1"))
        self.anna.refresh_from_db()
        self.assertTrue(self.anna.email_notifications)
        self.assertEqual(self.sent(Notification.REQUEST), 1)

    def test_owner_always_gets_email(self):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            notifications.notify(self.owner, self.company,
                                 Notification.SCHEDULE, "x", "", "/")
        self.assertEqual(len(mail.outbox), 1)
