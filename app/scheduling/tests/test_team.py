from django.test import TestCase
from django.urls import reverse

from .helpers import make_company, make_shift, make_staff
from .test_swaps import Base, at


class TeamViewTests(Base):
    def setUp(self):
        super().setUp()
        self.url = reverse("scheduling:my-team")
        self.client.force_login(self.anna_user)

    def enable(self):
        self.company.staff_see_team = True
        self.company.save()

    def test_off_by_default(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        page = self.client.get(reverse("scheduling:me"))
        self.assertNotContains(page, self.url)

    def test_shows_colleagues_when_enabled(self):
        self.enable()
        # i turni di test sono tra 5 e 6 giorni: cerchiamo la settimana giusta
        week = at(6, 14).date().isoformat()
        page = self.client.get(self.url + "?week=" + week)
        self.assertContains(page, "Luca")
        self.assertContains(page, "Anna")
        self.assertContains(page, self.url)  # link nel menu
        page = self.client.get(reverse("scheduling:me"))
        self.assertContains(page, "Turni dei colleghi")

    def test_does_not_leak_contract_hours(self):
        self.enable()
        week = at(6, 14).date().isoformat()
        page = self.client.get(self.url + "?week=" + week)
        self.assertNotContains(page, "straordin")
        self.assertNotContains(page, "contratto")

    def test_owner_cannot_use_staff_page(self):
        self.enable()
        self.client.force_login(self.owner)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)


class VisibilityToggleTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.client.force_login(self.owner)
        self.url = reverse("scheduling:team-visibility")

    def test_toggle_on_and_off(self):
        self.client.post(self.url, {"staff_see_team": "1"})
        self.company.refresh_from_db()
        self.assertTrue(self.company.staff_see_team)
        self.client.post(self.url, {"staff_see_team": "0"})
        self.company.refresh_from_db()
        self.assertFalse(self.company.staff_see_team)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_button_on_staff_list(self):
        page = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(page, "Mostra i turni dei colleghi")
