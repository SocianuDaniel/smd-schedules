from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .helpers import PASSWORD, make_company, make_staff

NEW = "Nuova-chiave-2027"


class ChangePasswordTests(TestCase):
    def setUp(self):
        self.user, self.company = make_company()
        self.client.force_login(self.user)
        self.url = reverse("smd-dash:user-change-password")

    def post(self, old):
        return self.client.post(self.url, {
            "old_password": old, "new_password1": NEW,
            "new_password2": NEW}, follow=True)

    def test_page_opens(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Salva password")

    def test_page_opens_for_employees(self):
        anna = make_staff(self.company, "Anna")
        anna.user = get_user_model().objects.create_user(
            email="anna@example.com", password=PASSWORD, is_active=True)
        anna.save()
        self.client.force_login(anna.user)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_password_changes_and_user_stays_logged_in(self):
        self.assertEqual(self.post(PASSWORD).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))
        self.assertEqual(
            self.client.get(reverse("smd-dash:dash")).status_code, 200)

    def test_wrong_old_password_is_refused(self):
        page = self.post("sbagliata")
        self.assertEqual(page.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_needs_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
