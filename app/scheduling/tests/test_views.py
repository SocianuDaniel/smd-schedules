from datetime import timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Location
from scheduling.models import StaffMember, WorkShift

from .helpers import (
    PASSWORD, ROME, add_location, dt, make_company, make_shift, make_staff,
)


class AccessTests(TestCase):
    def test_anonymous_is_sent_to_login(self):
        for name in ("week", "shift-add", "staff-list", "staff-add"):
            response = self.client.get(reverse(f"scheduling:{name}"))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn("login", response.url, name)

    def test_user_without_company_is_sent_home(self):
        user = get_user_model().objects.create_user(
            email="x@example.com", password=PASSWORD, is_active=True
        )
        self.client.force_login(user)
        response = self.client.get(reverse("scheduling:week"))
        self.assertRedirects(
            response, reverse("home:home"), fetch_redirect_response=False
        )

    def test_copy_week_needs_post(self):
        user, _ = make_company()
        self.client.force_login(user)
        response = self.client.get(reverse("scheduling:copy-week"))
        self.assertEqual(response.status_code, 405)


class IsolationTests(TestCase):
    """Un'azienda non deve vedere ne' toccare i dati di un'altra."""

    def setUp(self):
        self.user_a, self.company_a = make_company("a@example.com", "A")
        self.user_b, self.company_b = make_company("b@example.com", "B")
        self.staff_a = make_staff(self.company_a, "Alessia")
        self.shift_a = make_shift(
            self.company_a, self.staff_a, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17)
        )
        self.client.force_login(self.user_b)

    def test_cannot_open_or_change_foreign_objects(self):
        urls = [
            reverse("scheduling:shift-edit", args=[self.shift_a.pk]),
            reverse("scheduling:shift-delete", args=[self.shift_a.pk]),
            reverse("scheduling:staff-edit", args=[self.staff_a.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
            self.assertEqual(self.client.post(url, {}).status_code, 404, url)
        self.assertTrue(WorkShift.objects.filter(pk=self.shift_a.pk).exists())

    def test_calendar_and_staff_list_show_only_own_people(self):
        make_staff(self.company_b, "Beatrice")
        week = self.client.get(reverse("scheduling:week") + "?week=2026-12-07")
        self.assertContains(week, "Beatrice")
        self.assertNotContains(week, "Alessia")
        staff = self.client.get(reverse("scheduling:staff-list"))
        self.assertNotContains(staff, "Alessia")

    def test_cannot_schedule_foreign_staff_or_location(self):
        mine = make_staff(self.company_b, "Beatrice")
        response = self.client.post(reverse("scheduling:shift-add"), {
            "staff": self.staff_a.pk,
            "location": self.company_b.owner.locations.first().pk,
            "date": "2026-12-07", "start_time": "09:00", "end_time": "17:00",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WorkShift.objects.filter(company=self.company_b).count(), 0)

        response = self.client.post(reverse("scheduling:shift-add"), {
            "staff": mine.pk,
            "location": self.company_a.owner.locations.first().pk,
            "date": "2026-12-07", "start_time": "09:00", "end_time": "17:00",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WorkShift.objects.filter(company=self.company_b).count(), 0)

    def test_copy_week_only_copies_own_shifts(self):
        self.client.post(reverse("scheduling:copy-week"), {"week": "2026-12-07"})
        self.assertEqual(WorkShift.objects.count(), 1)


class ShiftViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.mario = make_staff(self.company)
        self.location = self.company.owner.locations.get()
        self.client.force_login(self.user)

    def payload(self, **overrides):
        data = {
            "staff": self.mario.pk, "location": self.location.pk,
            "date": "2026-12-07", "start_time": "09:00", "end_time": "17:00",
            "break_minutes": "30", "job_title": "Cassa", "note": "",
        }
        data.update(overrides)
        return data

    def test_week_page_renders(self):
        response = self.client.get(reverse("scheduling:week"))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("scheduling:week") + "?week=boh")
        self.assertEqual(response.status_code, 200)

    def test_create_shift_uses_company_timezone(self):
        response = self.client.post(reverse("scheduling:shift-add"), self.payload())
        self.assertRedirects(
            response, reverse("scheduling:week") + "?week=2026-12-07",
            fetch_redirect_response=False,
        )
        shift = WorkShift.objects.get()
        # Dicembre: Roma e' UTC+1.
        self.assertEqual(shift.start_at.astimezone(timezone.utc).hour, 8)
        self.assertEqual(shift.break_minutes, 30)
        self.assertEqual(shift.company, self.company)

    def test_end_before_start_means_next_day(self):
        self.client.post(
            reverse("scheduling:shift-add"),
            self.payload(start_time="22:00", end_time="06:00"),
        )
        shift = WorkShift.objects.get()
        self.assertEqual(shift.end_at.astimezone(ROME), dt(2026, 12, 8, 6))

    def test_overlap_shows_an_error_and_saves_nothing(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 13))
        response = self.client.post(
            reverse("scheduling:shift-add"),
            self.payload(start_time="12:00", end_time="16:00"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "si sovrappone")
        self.assertEqual(WorkShift.objects.count(), 1)

    def test_same_start_and_end_is_rejected(self):
        response = self.client.post(
            reverse("scheduling:shift-add"),
            self.payload(start_time="09:00", end_time="09:00"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_single_location_is_hidden_in_the_form(self):
        response = self.client.get(reverse("scheduling:shift-add"))
        self.assertContains(response, 'type="hidden" name="location"', html=False)

    def test_several_locations_show_a_select(self):
        add_location(self.company)
        response = self.client.get(reverse("scheduling:shift-add"))
        self.assertContains(response, '<select name="location"', html=False)

    def test_prefill_from_query_string(self):
        response = self.client.get(
            reverse("scheduling:shift-add")
            + f"?staff={self.mario.pk}&date=2026-12-09"
        )
        self.assertContains(response, 'value="2026-12-09"')

    def test_edit_shows_local_times_and_updates(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17), confirm=False)
        url = reverse("scheduling:shift-edit", args=[shift.pk])
        self.assertContains(self.client.get(url), 'value="09:00"')

        self.client.post(url, self.payload(start_time="10:00", end_time="18:00"))
        shift.refresh_from_db()
        self.assertEqual(shift.start_at.astimezone(ROME), dt(2026, 12, 7, 10))

    def test_edit_does_not_conflict_with_itself(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17), confirm=False)
        response = self.client.post(
            reverse("scheduling:shift-edit", args=[shift.pk]),
            self.payload(job_title="Cucina"),
        )
        self.assertEqual(response.status_code, 302)
        shift.refresh_from_db()
        self.assertEqual(shift.job_title, "Cucina")

    def test_delete_asks_then_deletes(self):
        shift = make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17), confirm=False)
        url = reverse("scheduling:shift-delete", args=[shift.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(WorkShift.objects.count(), 1)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(WorkShift.objects.count(), 0)

    def test_copy_week_view(self):
        make_shift(self.company, self.mario, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        response = self.client.post(
            reverse("scheduling:copy-week"), {"week": "2026-12-07"}
        )
        self.assertRedirects(
            response, reverse("scheduling:week") + "?week=2026-12-14",
            fetch_redirect_response=False,
        )
        self.assertEqual(WorkShift.objects.count(), 2)


class StaffViewTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)

    def test_create_staff(self):
        response = self.client.post(reverse("scheduling:staff-add"), {
            "first_name": "Giulia", "last_name": "Verdi",
            "is_active": "on",
        })
        self.assertRedirects(
            response, reverse("scheduling:staff-list"),
            fetch_redirect_response=False,
        )
        person = StaffMember.objects.get()
        self.assertEqual(person.company, self.company)

    def test_free_plan_limit_is_enforced_by_the_form(self):
        for i in range(10):
            make_staff(self.company, f"P{i}")
        response = self.client.post(reverse("scheduling:staff-add"), {
            "first_name": "Undicesimo", "is_active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "limite")
        self.assertEqual(StaffMember.objects.count(), 10)

    def test_deactivating_keeps_history(self):
        person = make_staff(self.company)
        make_shift(self.company, person, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        self.client.post(
            reverse("scheduling:staff-edit", args=[person.pk]),
            {"first_name": "Mario"},  # is_active assente = falso
        )
        person.refresh_from_db()
        self.assertFalse(person.is_active)
        self.assertEqual(WorkShift.objects.count(), 1)

    def test_list_shows_counts(self):
        make_staff(self.company)
        response = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(response, "Attivi: 1 su 10")


class LocationPlanTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)

    def add(self):
        return self.client.post(reverse("location:add"), {
            "name": "Seconda sede", "country_name": "IT",
        })

    def test_free_plan_cannot_add_a_second_location(self):
        self.assertRedirects(
            self.client.get(reverse("location:add")),
            reverse("location:dash"), fetch_redirect_response=False,
        )
        self.add()
        self.assertEqual(Location.objects.filter(owner=self.company.owner).count(), 1)

    def test_higher_plan_can(self):
        self.company.plan = "pro"
        self.company.save()
        response = self.add()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Location.objects.filter(owner=self.company.owner).count(), 2)

    def test_delete_page_and_delete_work(self):
        self.company.plan = "pro"
        self.company.save()
        extra = add_location(self.company, "Da eliminare")
        url = reverse("location:delete", args=[extra.slug])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(Location.objects.filter(pk=extra.pk).exists())

    def test_location_with_shifts_cannot_be_deleted(self):
        staff = make_staff(self.company)
        location = self.company.owner.locations.get()
        make_shift(self.company, staff, dt(2026, 12, 7, 9), dt(2026, 12, 7, 17))
        response = self.client.post(reverse("location:delete", args=[location.slug]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Location.objects.filter(pk=location.pk).exists())

    def test_cannot_delete_a_foreign_location(self):
        _, other = make_company("b@example.com", "B")
        foreign = other.owner.locations.get()
        response = self.client.post(reverse("location:delete", args=[foreign.slug]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Location.objects.filter(pk=foreign.pk).exists())
