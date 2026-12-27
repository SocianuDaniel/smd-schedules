"""Preposti: dipendenti che pianificano alcune sedi."""
import json
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase

from scheduling import notifications
from scheduling.models import (
    DayConfirmation, Notification, TimeOffRequest, WorkShift,
)

from .helpers import (
    PASSWORD, add_location, dt, make_company, make_shift, make_staff,
)

User = get_user_model()
MONDAY = "2026-12-07"


def make_user(email):
    return User.objects.create_user(
        email=email, password=PASSWORD, is_active=True
    )


class ManagerTestCase(TestCase):
    def setUp(self):
        self.owner, self.company = make_company(plan="pro")
        self.first = self.company.owner.locations.first()
        self.second = add_location(self.company, "Centro")
        self.boss_user = make_user("capo@example.com")
        self.boss = make_staff(
            self.company, "Capo", weekly_hours=20, user=self.boss_user
        )
        self.boss.manages.add(self.second)
        self.luca = make_staff(self.company, "Luca", weekly_hours=20)
        self.luca.locations.add(self.second)
        self.marta = make_staff(self.company, "Marta", weekly_hours=20)
        self.marta.locations.add(self.first)
        self.client.force_login(self.boss_user)

    def week(self, **params):
        params.setdefault("week", MONDAY)
        return self.client.get("/schedule/", params)


class ManagerAccessTests(ManagerTestCase):
    def test_manager_sees_only_the_staff_of_the_managed_location(self):
        page = self.week()
        self.assertContains(page, "Luca")
        self.assertNotContains(page, "Marta")

    def test_selector_lists_only_managed_locations(self):
        page = self.client.get("/schedule/", {"week": MONDAY})
        self.assertNotContains(page, "Tutte le sedi")  # una sede sola
        self.boss.manages.add(self.first)
        page = self.client.get("/schedule/", {"week": MONDAY})
        self.assertContains(page, "Tutte le sedi")
        self.assertContains(page, "Marta")

    def test_owner_still_sees_everyone(self):
        self.client.force_login(self.owner)
        page = self.week()
        self.assertContains(page, "Luca")
        self.assertContains(page, "Marta")

    def test_owner_only_pages_are_closed_to_managers(self):
        for url in ("/schedule/staff/", "/schedule/settings/",
                    "/schedule/piano/", "/schedule/stats/",
                    f"/schedule/staff/{self.luca.pk}/contracts/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)

    def test_ordinary_staff_cannot_plan(self):
        user = make_user("luca@example.com")
        self.luca.user = user
        self.luca.save()
        self.client.force_login(user)
        self.assertEqual(self.client.get("/schedule/").status_code, 302)

    def test_manager_without_the_plan_loses_access(self):
        self.company.plan = "free"
        self.company.save()
        self.assertEqual(self.week().status_code, 302)

    def test_inactive_manager_has_no_access(self):
        self.boss.is_active = False
        self.boss.save()
        self.assertEqual(self.week().status_code, 302)

    def test_menu_offers_the_planning_for_managers_only(self):
        page = self.client.get("/schedule/me/")
        self.assertContains(page, "Pianificazione")
        user = make_user("luca@example.com")
        self.luca.user = user
        self.luca.save()
        self.client.force_login(user)
        self.assertNotContains(self.client.get("/schedule/me/"),
                               "Pianificazione")


class ManagerShiftTests(ManagerTestCase):
    def post_shift(self, person, location):
        return self.client.post("/schedule/shift/add/", {
            "staff": person.pk, "location": location.pk,
            "date": MONDAY, "start_time": "09:00", "end_time": "13:00",
        })

    def test_manager_creates_a_shift_in_the_managed_location(self):
        self.assertEqual(self.post_shift(self.luca, self.second).status_code,
                         302)
        self.assertEqual(WorkShift.objects.filter(
            location=self.second).count(), 1)

    def test_manager_cannot_use_another_location(self):
        response = self.post_shift(self.marta, self.first)
        self.assertEqual(response.status_code, 200)  # form con errore
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_manager_cannot_plan_staff_of_other_locations(self):
        self.post_shift(self.marta, self.second)
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_manager_cannot_touch_shifts_of_other_locations(self):
        other = make_shift(
            self.company, self.marta, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13),
            location=self.first,
        )
        self.assertEqual(
            self.client.get(f"/schedule/shift/{other.pk}/edit/").status_code,
            404)
        self.assertEqual(self.client.post(
            f"/schedule/shift/{other.pk}/delete/").status_code, 404)
        self.assertTrue(WorkShift.objects.filter(pk=other.pk).exists())

    def test_day_planner_only_for_managed_locations(self):
        page = self.client.get("/schedule/day/", {
            "date": MONDAY, "location": self.first.pk,
        })
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["location"], self.second)

    def test_day_save_refuses_other_locations(self):
        body = {"date": MONDAY, "location": self.first.pk,
                "employees": []}
        response = self.client.post(
            "/schedule/day/save/", json.dumps(body),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 404)

    def test_day_save_works_for_managed_location(self):
        body = {"date": MONDAY, "location": self.second.pk, "employees": [
            {"id": self.luca.pk, "deleted": [],
             "shifts": [{"id": None, "start": 9, "end": 13}]}]}
        response = self.client.post(
            "/schedule/day/save/", json.dumps(body),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WorkShift.objects.get().location, self.second)

    def test_week_confirm_only_touches_managed_locations(self):
        make_shift(self.company, self.luca, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), location=self.second, confirm=False)
        make_shift(self.company, self.marta, dt(2026, 12, 7, 9),
                   dt(2026, 12, 7, 13), location=self.first, confirm=False)
        self.client.post("/schedule/week/confirm/", {"week": MONDAY})
        self.assertEqual(
            list(DayConfirmation.objects.values_list("location", flat=True)),
            [self.second.pk],
        )

    def test_day_off_only_for_own_staff(self):
        self.client.post("/schedule/off/", {
            "staff": self.marta.pk, "date": MONDAY, "action": "set",
            "week": MONDAY,
        })
        self.assertFalse(self.marta.days_off.exists())
        self.client.post("/schedule/off/", {
            "staff": self.luca.pk, "date": MONDAY, "action": "set",
            "week": MONDAY,
        })
        self.assertTrue(self.luca.days_off.exists())


class ManagerRequestTests(ManagerTestCase):
    def ask(self, person):
        start = date.today() + timedelta(days=10)
        return TimeOffRequest.objects.create(
            company=self.company, staff=person, kind="off",
            start_date=start, end_date=start,
        )

    def test_manager_sees_requests_of_his_staff_only(self):
        self.ask(self.luca)
        self.ask(self.marta)
        page = self.client.get("/schedule/requests/")
        self.assertContains(page, "Luca")
        self.assertNotContains(page, "Marta")

    def test_manager_decides_for_his_staff(self):
        item = self.ask(self.luca)
        self.client.post(f"/schedule/requests/{item.pk}/decide/",
                         {"action": "approve"})
        item.refresh_from_db()
        self.assertEqual(item.status, TimeOffRequest.APPROVED)

    def test_manager_cannot_decide_for_other_locations(self):
        item = self.ask(self.marta)
        response = self.client.post(
            f"/schedule/requests/{item.pk}/decide/", {"action": "approve"})
        self.assertEqual(response.status_code, 404)
        item.refresh_from_db()
        self.assertEqual(item.status, TimeOffRequest.PENDING)

    def test_request_alerts_owner_and_the_right_manager(self):
        self.boss_user.set_password(PASSWORD)
        self.boss_user.save()
        notifications.request_created(self.ask(self.luca))
        notifications.request_created(self.ask(self.marta))
        owner_titles = Notification.objects.filter(
            user=self.owner).count()
        boss_titles = list(Notification.objects.filter(
            user=self.boss_user).values_list("title", flat=True))
        self.assertEqual(owner_titles, 2)
        self.assertEqual(boss_titles, ["Nuova richiesta di Luca"])

    def test_pending_badge_counts_only_his_requests(self):
        self.ask(self.luca)
        self.ask(self.marta)
        response = self.client.get("/schedule/me/")
        self.assertEqual(response.context["pending_requests"], 1)


class StaffFormManagerTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company(plan="pro")
        add_location(self.company, "Centro")
        self.client.force_login(self.owner)

    def test_owner_can_make_someone_a_manager(self):
        page = self.client.get("/schedule/staff/add/")
        self.assertContains(page, "Preposto delle sedi")
        centro = self.company.owner.locations.get(name="Centro")
        self.client.post("/schedule/staff/add/", {
            "first_name": "Anna", "manages": [centro.pk],
        })
        self.assertEqual(
            list(self.company.staff.get().manages.all()), [centro])
        self.assertContains(
            self.client.get("/schedule/staff/"), "Preposto")

    def test_free_plan_has_no_managers(self):
        self.company.plan = "free"
        self.company.save()
        self.assertNotContains(
            self.client.get("/schedule/staff/add/"), "Preposto delle sedi")
