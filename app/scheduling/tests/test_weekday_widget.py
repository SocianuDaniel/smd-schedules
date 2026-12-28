from django.test import TestCase
from django.urls import reverse

from .helpers import make_company, make_contract, make_staff


class WeekdayWidgetTests(TestCase):
    def setUp(self):
        self.owner, self.company = make_company()
        self.person = make_staff(self.company, "Anna")
        self.client.force_login(self.owner)

    def page(self):
        return self.client.get(
            reverse("scheduling:staff-contracts", args=[self.person.pk]))

    def test_rest_days_are_in_one_row_of_checkboxes(self):
        page = self.page()
        self.assertContains(page, 'class="weekday-checks"')
        self.assertContains(page, 'type="checkbox"', count=7)
        self.assertContains(page, "form-check form-check-inline weekday-check",
                            count=7)

    def test_labels_are_short_with_full_name_as_hint(self):
        page = self.page()
        self.assertContains(page, 'title="Lunedì">Lun</label>')
        self.assertContains(page, 'title="Domenica">Dom</label>')

    def test_saved_rest_days_are_checked(self):
        make_contract(self.company, self.person, 40, rest_days="5,6")
        contract = self.person.contracts.first()
        page = self.client.get(reverse(
            "scheduling:contract-edit", args=[self.person.pk, contract.pk]))
        html = page.content.decode()
        for value in ("5", "6"):
            tag = html.split(f'value="{value}"')[1].split(">")[0]
            self.assertIn("checked", tag)
        tag = html.split('value="0"')[1].split(">")[0]
        self.assertNotIn("checked", tag)

    def test_saving_rest_days_still_works(self):
        resp = self.client.post(
            reverse("scheduling:staff-contracts", args=[self.person.pk]),
            {"kind": "contract", "start_date": "2030-01-01",
             "weekly_hours": "40", "rest_days": ["5", "6"], "note": ""},
        )
        self.assertEqual(resp.status_code, 302)
        contract = self.person.contracts.get(start_date="2030-01-01")
        self.assertEqual(contract.rest_days, "5,6")
