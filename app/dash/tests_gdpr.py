import json
from datetime import timedelta
from io import StringIO
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Owner
from dash import gdpr
from scheduling.models import (
    Company, ConsultantAccess, StaffMember, WorkShift,
)
from scheduling.tests.helpers import (
    PASSWORD, dt, make_company, make_shift, make_staff,
)
from support.models import Ticket

User = get_user_model()


def link_user(person, email):
    user = User.objects.create_user(
        email=email, password=PASSWORD, is_active=True)
    person.user = user
    person.save()
    return user


class ExportTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")
        self.other_owner, self.other = make_company(
            email="b@example.com", name="Azienda B")
        make_staff(self.other, "Segreta")
        self.client.force_login(self.owner)

    def test_owner_export_has_own_data_only(self):
        resp = self.client.get(reverse("smd-dash:data-export"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp["Content-Disposition"])
        text = resp.content.decode()
        data = json.loads(text)
        self.assertEqual(data["tipo"], "titolare")
        self.assertEqual(data["account"]["email"], self.owner.email)
        self.assertEqual(len(data["dipendenti"]), 1)
        self.assertNotIn("Segreta", text)
        self.assertNotIn("b@example.com", text)

    def test_export_never_contains_password_hash(self):
        resp = self.client.get(reverse("smd-dash:data-export"))
        text = resp.content.decode()
        self.assertNotIn("pbkdf2", text)
        self.assertNotIn('"password"', text)
        self.assertNotIn("is_superuser", text)

    def test_staff_export_is_only_their_own(self):
        user = link_user(self.anna, "anna@example.com")
        make_staff(self.company, "Marco")
        self.client.force_login(user)
        data = json.loads(self.client.get(
            reverse("smd-dash:data-export")).content)
        self.assertEqual(data["tipo"], "dipendente")
        self.assertEqual(data["scheda"]["first_name"], "Anna")
        self.assertNotIn("Marco", json.dumps(data))

    def test_requires_login(self):
        self.client.logout()
        resp = self.client.get(reverse("smd-dash:data-export"))
        self.assertEqual(resp.status_code, 302)


class DeleteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")
        self.anna_user = link_user(self.anna, "anna@example.com")
        self.b_owner, self.b_company = make_company(
            email="b@example.com", name="Azienda B")
        self.b_staff = make_staff(self.b_company, "Bea")
        Ticket.objects.create(company=self.company, opened_by=self.owner,
                              subject="x")
        self.url = reverse("smd-dash:account-delete")
        self.client.force_login(self.owner)

    def delete(self, **extra):
        data = {"password": PASSWORD, "confirm": "ELIMINA"}
        data.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, data)

    def purge(self, days=8):
        Company.objects.filter(pk=self.company.pk).update(
            deletion_requested_at=timezone.now() - timedelta(days=days))
        with self.captureOnCommitCallbacks(execute=True):
            return gdpr.purge_due()

    def test_page_shows_forms(self):
        page = self.client.get(reverse("smd-dash:privacy-data"))
        self.assertContains(page, "Scarica i miei dati")
        self.assertContains(page, "Programma l'eliminazione")

    def test_delete_is_only_scheduled_at_first(self):
        resp = self.delete()
        self.assertRedirects(resp, reverse("smd-dash:privacy-data"),
                             fetch_redirect_response=False)
        self.company.refresh_from_db()
        self.assertIsNotNone(self.company.deletion_requested_at)
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())
        self.assertTrue(StaffMember.objects.filter(pk=self.anna.pk).exists())

    def test_account_keeps_working_with_a_warning_and_cancel_button(self):
        self.delete()
        page = self.client.get(reverse("smd-dash:privacy-data"))
        self.assertContains(page, "Annulla l'eliminazione")
        self.assertContains(page, "programmata per il")
        self.assertNotContains(page, "Programma l'eliminazione")
        self.assertContains(self.client.get("/schedule/"),
                            "L'eliminazione del tuo account")

    def test_cancel_restores_the_account(self):
        self.delete()
        self.client.post(reverse("smd-dash:account-delete-cancel"))
        self.company.refresh_from_db()
        self.assertIsNone(self.company.deletion_requested_at)
        future = timezone.now() + timedelta(days=30)
        self.assertEqual(gdpr.purge_due(now=future), 0)
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())

    def test_requesting_twice_keeps_the_first_date(self):
        self.delete()
        self.company.refresh_from_db()
        first = self.company.deletion_requested_at
        self.delete()
        self.company.refresh_from_db()
        self.assertEqual(self.company.deletion_requested_at, first)

    def test_nothing_is_deleted_before_seven_days(self):
        self.delete()
        self.assertEqual(self.purge(days=6), 0)
        self.assertTrue(Company.objects.filter(pk=self.company.pk).exists())

    def test_after_seven_days_it_removes_everything_of_this_company_only(self):
        self.delete()
        self.assertEqual(self.purge(), 1)
        self.assertFalse(User.objects.filter(pk=self.owner.pk).exists())
        self.assertFalse(Company.objects.filter(pk=self.company.pk).exists())
        self.assertFalse(StaffMember.objects.filter(
            pk=self.anna.pk).exists())
        self.assertFalse(User.objects.filter(pk=self.anna_user.pk).exists())
        self.assertEqual(Ticket.objects.count(), 0)
        # l'altra azienda e' intatta
        self.assertTrue(Company.objects.filter(pk=self.b_company.pk).exists())
        self.assertTrue(StaffMember.objects.filter(
            pk=self.b_staff.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.b_owner.pk).exists())

    def test_purge_with_shifts_works(self):
        make_shift(self.company, self.anna, dt(2030, 3, 4, 9),
                   dt(2030, 3, 4, 17))
        self.delete()
        self.purge()
        self.assertEqual(WorkShift.objects.filter(
            company=self.company).count(), 0)
        self.assertFalse(Owner.objects.filter(user_id=self.owner.pk).exists())

    def test_emails_for_the_request_and_for_the_deletion(self):
        self.delete()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("programmata", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["a@example.com"])
        self.purge()
        self.assertTrue(any("eliminato" in m.subject for m in mail.outbox))

    def test_command_purges_due_accounts(self):
        self.delete()
        Company.objects.filter(pk=self.company.pk).update(
            deletion_requested_at=timezone.now() - timedelta(days=9))
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command("purge_deleted_accounts", stdout=out)
        self.assertIn("1", out.getvalue())
        self.assertFalse(Company.objects.filter(pk=self.company.pk).exists())

    def test_consultant_only_for_this_company_is_removed_others_stay(self):
        only = User.objects.create_user(email="solo@example.com",
                                        is_active=True)
        both = User.objects.create_user(email="due@example.com",
                                        is_active=True)
        ConsultantAccess.objects.create(company=self.company, user=only)
        ConsultantAccess.objects.create(company=self.company, user=both)
        ConsultantAccess.objects.create(company=self.b_company, user=both)
        self.delete()
        self.purge()
        self.assertFalse(User.objects.filter(pk=only.pk).exists())
        self.assertTrue(User.objects.filter(pk=both.pk).exists())
        self.assertEqual(ConsultantAccess.objects.count(), 1)

    def not_scheduled(self):
        self.company.refresh_from_db()
        self.assertIsNone(self.company.deletion_requested_at)

    def test_wrong_password_deletes_nothing(self):
        self.delete(password="sbagliata")
        self.not_scheduled()

    def test_missing_confirmation_word_deletes_nothing(self):
        self.delete(confirm="boh")
        self.not_scheduled()

    def test_get_does_not_delete(self):
        self.client.get(self.url)
        self.not_scheduled()

    def test_staff_cannot_delete_account(self):
        self.client.force_login(self.anna_user)
        self.delete()
        self.assertTrue(User.objects.filter(pk=self.anna_user.pk).exists())
        self.assertTrue(Company.objects.filter(pk=self.company.pk).exists())

    def test_admin_account_cannot_be_deleted(self):
        admin = User.objects.create_superuser(
            email="root@example.com", password=PASSWORD)
        self.client.force_login(admin)
        self.delete()
        self.assertTrue(User.objects.filter(pk=admin.pk).exists())

    def test_brute_force_on_password_is_throttled(self):
        for _ in range(8):
            self.delete(password="no")
        self.delete()  # password giusta ma gia' bloccato
        self.not_scheduled()
