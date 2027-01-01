"""Consulente del lavoro: invito, accesso in sola lettura, ore del mese."""
from datetime import date

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from scheduling import consultant
from scheduling.models import ConsultantAccess

from .helpers import dt, make_company, make_shift, make_staff

User = get_user_model()


class ConsultantTestCase(TestCase):
    def setUp(self):
        self.owner, self.company = make_company(plan="pro")
        self.anna = make_staff(self.company, "Anna", weekly_hours=20)

    def invite(self, email="paghe@example.com"):
        self.client.force_login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("scheduling:consultant"),
                                    {"email": email}, follow=True)

    def consultant_user(self, email="paghe@example.com"):
        self.invite(email)
        return User.objects.get(email=email)


class InviteTests(ConsultantTestCase):
    def test_owner_invites_a_new_consultant(self):
        resp = self.invite()
        self.assertContains(resp, "Invito inviato a paghe@example.com")
        user = User.objects.get(email="paghe@example.com")
        self.assertFalse(user.has_usable_password())
        self.assertTrue(ConsultantAccess.objects.filter(
            company=self.company, user=user).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.company.name, mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["paghe@example.com"])

    def test_same_consultant_cannot_be_invited_twice(self):
        self.invite()
        resp = self.invite()
        self.assertContains(resp, "abilitato")
        self.assertContains(resp, "gia")
        self.assertEqual(ConsultantAccess.objects.count(), 1)

    def test_existing_account_is_linked_not_duplicated(self):
        other, other_company = make_company("b@example.com", "Azienda B",
                                            plan="pro")
        self.invite("b@example.com")
        self.assertEqual(User.objects.filter(email="b@example.com").count(),
                         1)
        self.assertTrue(ConsultantAccess.objects.filter(
            company=self.company, user=other).exists())

    def test_own_address_and_employees_are_refused(self):
        resp = self.invite(self.owner.email)
        self.assertContains(resp, "tuo indirizzo")
        user = User.objects.create_user(email="anna@example.com",
                                        is_active=True)
        self.anna.user = user
        self.anna.save()
        resp = self.invite("anna@example.com")
        self.assertContains(resp, "tuo dipendente")
        self.assertEqual(ConsultantAccess.objects.count(), 0)

    def test_invalid_email_is_refused(self):
        self.assertContains(self.invite("non-una-email"), "non valido")

    def test_free_plan_cannot_invite(self):
        self.company.plan = "free"
        self.company.save()
        resp = self.invite()
        self.assertContains(resp, "Pro e Business")
        self.assertEqual(ConsultantAccess.objects.count(), 0)

    def test_owner_revokes_access(self):
        user = self.consultant_user()
        access = ConsultantAccess.objects.get()
        self.client.post(reverse("scheduling:consultant-revoke",
                                 args=[access.pk]))
        self.assertEqual(ConsultantAccess.objects.count(), 0)
        self.client.force_login(user)
        self.assertEqual(self.client.get(
            reverse("scheduling:consultant-home")).status_code, 302)

    def test_only_the_owner_of_the_company_can_revoke(self):
        self.consultant_user()
        access = ConsultantAccess.objects.get()
        other, _ = make_company("b@example.com", "Azienda B", plan="pro")
        self.client.force_login(other)
        resp = self.client.post(reverse("scheduling:consultant-revoke",
                                        args=[access.pk]))
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(ConsultantAccess.objects.count(), 1)


class AccessTests(ConsultantTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.consultant_user()
        self.user.set_password("pass12345")
        self.user.save()
        self.client.force_login(self.user)

    def test_consultant_sees_only_his_companies(self):
        other, other_company = make_company("b@example.com", "Azienda B",
                                            plan="pro")
        page = self.client.get(reverse("scheduling:consultant-home"))
        self.assertContains(page, self.company.name)
        self.assertNotContains(page, "Azienda B")
        resp = self.client.get(reverse("scheduling:consultant-hours",
                                       args=[other_company.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_menu_is_the_consultant_one(self):
        page = self.client.get(reverse("scheduling:consultant-home"))
        self.assertContains(page, "Le aziende che seguo")
        self.assertNotContains(page, "Il mio piano")
        self.assertNotContains(page, "Pianificazione")

    def test_consultant_cannot_use_the_owner_pages(self):
        for name in ("scheduling:week", "scheduling:staff-list",
                     "scheduling:settings", "scheduling:plan"):
            try:
                url = reverse(name)
            except Exception:
                continue
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, name)

    def test_plain_users_have_no_consultant_pages(self):
        stranger = User.objects.create_user(email="x@example.com",
                                            is_active=True)
        self.client.force_login(stranger)
        resp = self.client.get(reverse("scheduling:consultant-home"))
        self.assertEqual(resp.status_code, 302)

    def test_company_that_drops_to_free_disappears(self):
        self.company.plan = "free"
        self.company.save()
        page = self.client.get(reverse("scheduling:consultant-home"))
        self.assertNotContains(page, self.company.name)
        resp = self.client.get(reverse("scheduling:consultant-hours",
                                       args=[self.company.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_login_lands_on_the_consultant_page(self):
        self.client.logout()
        resp = self.client.post(reverse("smd-dash:user-login"), {
            "username": self.user.email, "password": "pass12345"})
        self.assertRedirects(
            resp, reverse("scheduling:consultant-home"),
            fetch_redirect_response=False)


class HoursTests(ConsultantTestCase):
    def setUp(self):
        super().setUp()
        # 2030-03-04 e' lunedi'
        make_shift(self.company, self.anna, dt(2030, 3, 4, 9),
                   dt(2030, 3, 4, 17), confirm=True)
        make_shift(self.company, self.anna, dt(2030, 3, 5, 9),
                   dt(2030, 3, 5, 13), confirm=True)
        self.user = self.consultant_user()
        self.client.force_login(self.user)

    def url(self, **params):
        return reverse("scheduling:consultant-hours",
                       args=[self.company.pk]) + (
            "?" + "&".join(f"{k}={v}" for k, v in params.items())
            if params else "")

    def test_report_adds_up_the_confirmed_hours(self):
        report = consultant.month_report(self.company, 2030, 3)
        [row] = report["rows"]
        self.assertEqual(row["name"], "Anna")
        self.assertEqual(float(row["worked"]), 12.0 - self.pause(row))
        self.assertEqual(row["days"], 2)

    def pause(self, row):
        # i turni di test non hanno pausa
        return 0.0

    def test_draft_days_are_not_counted(self):
        make_shift(self.company, self.anna, dt(2030, 3, 6, 9),
                   dt(2030, 3, 6, 17), confirm=False)
        [row] = consultant.month_report(self.company, 2030, 3)["rows"]
        self.assertEqual(row["days"], 2)

    def test_other_months_are_left_out(self):
        [row] = consultant.month_report(self.company, 2030, 4)["rows"]
        self.assertEqual((row["worked"], row["days"]), (0, 0))

    def test_page_shows_the_table_and_the_month_links(self):
        page = self.client.get(self.url(month="2030-03"))
        self.assertContains(page, "Anna")
        self.assertContains(page, "month=2030-02")
        self.assertContains(page, "month=2030-04")

    def test_summary_csv(self):
        resp = self.client.get(self.url(month="2030-03", csv="summary"))
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment", resp["Content-Disposition"])
        text = resp.content.decode("utf-8")
        self.assertTrue(text.startswith("\ufeffDipendente;"))
        self.assertIn("Anna;2;12,0;0,0;12,0;", text)

    def test_detail_csv_has_one_row_per_day(self):
        text = self.client.get(
            self.url(month="2030-03", csv="detail")).content.decode()
        self.assertIn("Anna;04/03/2030;8,0", text)
        self.assertIn("Anna;05/03/2030;4,0", text)

    def test_bad_month_falls_back_to_the_current_one(self):
        self.assertEqual(consultant.parse_month("boh", date(2030, 3, 9)),
                         (2030, 3))
        self.assertEqual(consultant.parse_month("2030-13", date(2030, 3, 9)),
                         (2030, 3))
