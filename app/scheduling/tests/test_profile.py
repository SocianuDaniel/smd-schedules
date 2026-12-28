from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Comune, ComuneCap, Provincia, Regione

from .helpers import make_company, make_staff

User = get_user_model()


class StaffProfileTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna")
        self.user = User.objects.create_user(
            email="anna@example.com", password="pass12345", is_active=True)
        self.anna.user = self.user
        self.anna.save()
        reg = Regione.objects.create(codice_istat=1, nome="Lombardia")
        prov = Provincia.objects.create(
            codice_istat=1, nome="Milano", regione=reg)
        com = Comune.objects.create(
            codice_istat=1, denominazione="Milano", regione=reg,
            provincia=prov)
        self.cap = ComuneCap.objects.create(comune=com, cap="20100")
        self.reg, self.prov, self.com = reg, prov, com
        self.url = reverse("scheduling:my-profile")

    def test_requires_staff_account(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_page_has_only_safe_fields(self):
        self.client.force_login(self.user)
        page = self.client.get(self.url)
        self.assertContains(page, "street_name")
        self.assertNotContains(page, "vat_number")
        self.assertNotContains(page, "social_security_number")

    def test_saves_address_and_syncs_name(self):
        self.client.force_login(self.user)
        resp = self.client.post(self.url, {
            "first_name": "Anna Maria", "last_name": "Rossi",
            "street_name": "Via Roma", "street_number": "5",
            "mobile_phone": "3331234567", "phone": "",
            "regione": self.reg.pk, "provincia": self.prov.pk,
            "comune": self.com.pk, "comune_cap": self.cap.pk,
        })
        self.assertRedirects(resp, self.url)
        self.user.refresh_from_db()
        self.anna.refresh_from_db()
        self.assertEqual(self.user.street_name, "Via Roma")
        self.assertEqual(self.user.comune_cap, self.cap)
        self.assertEqual(self.anna.first_name, "Anna Maria")
        self.assertEqual(self.anna.last_name, "Rossi")

    def test_cannot_change_other_fields(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "first_name": "Anna", "vat_number": "X", "is_staff": "on",
            "company_name": "Hack",
        })
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)
        self.assertEqual(self.user.vat_number, "")
        self.assertEqual(self.user.company_name, "")


class OwnerProfileTests(TestCase):
    def test_owner_can_open_view_and_edit(self):
        owner, _ = make_company()
        self.client.force_login(owner)
        view = self.client.get(reverse("smd-dash:profile-view"))
        self.assertContains(view, "Il mio profilo")
        edit = self.client.get(
            reverse("smd-dash:profile-edit", args=[owner.owner.pk]))
        self.assertEqual(edit.status_code, 200)
        self.assertContains(edit, "id_regione")


class FreePlanLimitTests(TestCase):
    def test_eleventh_employee_is_refused(self):
        owner, company = make_company()
        for i in range(10):
            make_staff(company, f"P{i}")
        self.client.force_login(owner)
        page = self.client.get(reverse("scheduling:staff-add"))
        self.assertNotEqual(page.status_code, 500)
        resp = self.client.post(reverse("scheduling:staff-add"), {
            "first_name": "Undicesimo", "last_name": "X", "is_active": "on"})
        self.assertFalse(company.staff.filter(first_name="Undicesimo").exists())
        self.assertEqual(company.staff.count(), 10)
        self.assertIn(resp.status_code, (200, 302))


class ChartsTests(StaffProfileTests):
    def test_staff_profile_has_charts(self):
        self.client.force_login(self.user)
        page = self.client.get(self.url)
        self.assertContains(page, "conic-gradient")
        self.assertContains(page, "Ore lavorate")

    def test_owner_profile_has_charts(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("smd-dash:profile-view"))
        self.assertContains(page, "conic-gradient")
        self.assertContains(page, "Dipendenti")


class PublicPagesTests(TestCase):
    def test_landing_page(self):
        page = self.client.get(reverse("home:home"))
        self.assertContains(page, "Inizia gratis")
        self.assertContains(page, reverse("owner:register"))

    def test_register_and_activation_pages(self):
        self.assertContains(
            self.client.get(reverse("owner:register")), "Crea il tuo account"
        )
