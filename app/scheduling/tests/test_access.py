from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .helpers import dt, make_company, make_shift, make_staff

User = get_user_model()
SEND = "scheduling.access.tasks.send_html_email.delay"


class InviteTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", email="anna@example.com",
                               weekly_hours=40)
        self.client.force_login(self.owner)
        self.url = reverse("scheduling:staff-invite", args=[self.anna.pk])

    def invite(self, url=None):
        return self.client.post(url or self.url, follow=True)

    @patch(SEND)
    def test_invite_creates_user_and_sends_email(self, send):
        response = self.invite()
        self.assertContains(response, "Invito inviato a anna@example.com")
        self.anna.refresh_from_db()
        self.assertEqual(self.anna.user.email, "anna@example.com")
        self.assertFalse(self.anna.user.has_usable_password())
        self.assertIsNotNone(self.anna.invited_at)
        subject, message, _, recipients = send.call_args.args
        self.assertEqual(recipients, ["anna@example.com"])
        self.assertIn("/password-reset-confirm/", message)
        self.assertIn("Azienda A", subject)

    @patch(SEND)
    def test_link_in_the_email_sets_the_password(self, send):
        self.invite()
        message = send.call_args.args[1]
        link = message.split('href="')[1].split('"')[0]
        path = "/" + link.split("://")[1].split("/", 1)[1]
        client = Client()
        page = client.get(path, follow=True)
        self.assertEqual(page.status_code, 200)
        form_url = page.request["PATH_INFO"]
        done = client.post(form_url, {
            "new_password1": "Nuova-pass-98765",
            "new_password2": "Nuova-pass-98765"})
        self.assertEqual(done.status_code, 302)
        self.assertTrue(client.login(
            username="anna@example.com", password="Nuova-pass-98765"))

    @patch(SEND)
    def test_resend_while_pending_reuses_the_user(self, send):
        self.invite()
        self.invite()
        self.assertEqual(send.call_count, 2)
        self.assertEqual(User.objects.filter(
            email="anna@example.com").count(), 1)

    @patch(SEND)
    def test_no_invite_when_already_active(self, send):
        self.invite()
        self.anna.refresh_from_db()
        self.anna.user.set_password("x-pass-12345")
        self.anna.user.save()
        self.assertContains(self.invite(), "ha gia&#x27; accesso")
        self.assertEqual(send.call_count, 1)

    @patch(SEND)
    def test_needs_an_email(self, send):
        luca = make_staff(self.company, "Luca")
        url = reverse("scheduling:staff-invite", args=[luca.pk])
        self.assertContains(self.invite(url), "manca l&#x27;email")
        send.assert_not_called()

    @patch(SEND)
    def test_email_of_existing_account_is_refused(self, send):
        make_staff(self.company, "Duplicato", email=self.owner.email,
                   weekly_hours=40)
        dup = self.company.staff.get(first_name="Duplicato")
        url = reverse("scheduling:staff-invite", args=[dup.pk])
        self.assertContains(self.invite(url), "gia&#x27; registrata")
        send.assert_not_called()

    @patch(SEND)
    def test_inactive_person_is_refused(self, send):
        self.anna.is_active = False
        self.anna.save()
        self.assertContains(self.invite(), "non e&#x27; attivo")
        send.assert_not_called()

    @patch(SEND)
    def test_only_post_and_only_own_company(self, send):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo", email="s@example.com")
        url = reverse("scheduling:staff-invite", args=[stranger.pk])
        self.assertEqual(self.client.post(url).status_code, 404)
        send.assert_not_called()

    @patch(SEND)
    def test_staff_list_shows_state(self, send):
        page = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(page, "Invita")
        self.invite()
        page = self.client.get(reverse("scheduling:staff-list"))
        self.assertContains(page, "Invitato")
        self.assertContains(page, "Reinvia")


class EmployeeAreaTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)
        self.luca = make_staff(self.company, "Luca")
        self.user = User.objects.create_user(
            email="anna@example.com", password="pass12345", is_active=True)
        self.anna.user = self.user
        self.anna.save()
        make_shift(self.company, self.anna, dt(2026, 12, 15, 9),
                   dt(2026, 12, 15, 13))
        make_shift(self.company, self.luca, dt(2026, 12, 15, 14),
                   dt(2026, 12, 15, 22))
        self.client.force_login(self.user)
        self.url = reverse("scheduling:me")

    def test_sees_only_own_shifts(self):
        page = self.client.get(self.url, {"week": "2026-12-14"})
        self.assertContains(page, "09:00–13:00")
        self.assertNotContains(page, "14:00–22:00")
        self.assertNotContains(page, "Luca")
        self.assertContains(page, "su 20,0 di contratto")

    def test_week_navigation_and_bad_value(self):
        page = self.client.get(self.url, {"week": "boh"})
        self.assertEqual(page.status_code, 200)
        page = self.client.get(self.url, {"week": "2026-12-21"})
        self.assertNotContains(page, "09:00–13:00")

    def test_off_and_rest_are_shown(self):
        from scheduling.models import DayOff
        DayOff.objects.create(company=self.company, staff=self.anna,
                              date=date(2026, 12, 16))
        page = self.client.get(self.url, {"week": "2026-12-14"})
        self.assertContains(page, ">off<")

    def test_employee_cannot_use_owner_pages(self):
        for name in ("scheduling:week", "scheduling:staff-list",
                     "scheduling:day"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertEqual(response.url, reverse("home:home"))
        url = reverse("scheduling:staff-invite", args=[self.luca.pk])
        self.assertEqual(self.client.post(url).status_code, 302)

    def test_owner_and_anonymous_cannot_open_it(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_inactive_employee_is_locked_out(self):
        self.anna.is_active = False
        self.anna.save()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_login_lands_on_my_schedule(self):
        client = Client()
        response = client.post(reverse("smd-dash:user-login"), {
            "username": "anna@example.com", "password": "pass12345"})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        # La dashboard del titolare rimanda l'area del dipendente.
        response = client.get(reverse("smd-dash:dash"))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)

    def test_menu_is_the_employee_one(self):
        page = self.client.get(self.url)
        self.assertContains(page, "I miei orari")
        self.assertNotContains(page, "Area personale")
        self.assertNotContains(
            page, 'href="%s"' % reverse("scheduling:week"))

    def test_isolation_between_companies(self):
        _, other = make_company("b@example.com", "Azienda B")
        stranger = make_staff(other, "Estraneo")
        make_shift(other, stranger, dt(2026, 12, 15, 9), dt(2026, 12, 15, 17))
        page = self.client.get(self.url, {"week": "2026-12-14"})
        self.assertNotContains(page, "09:00–17:00")
