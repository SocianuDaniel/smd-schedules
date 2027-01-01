import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.forms import CreateLocationForm
from scheduling import services

from .helpers import dt, make_company, make_shift, make_staff


class LanguageTests(TestCase):
    """Il sito e' in italiano; le misure nel CSS restano con il punto."""

    def test_register_and_login_are_in_italian(self):
        page = self.client.get(reverse("owner:register"))
        self.assertContains(page, "Conferma password")
        self.assertNotContains(page, "Password confirmation")
        self.assertNotContains(page, "Your password")

    def test_password_errors_are_in_italian(self):
        page = self.client.post(reverse("owner:register"), {
            "email": "x@example.com", "password1": "abc",
            "password2": "abc"})
        self.assertContains(page, "troppo corta")
        self.assertNotContains(page, "This password")

    def test_location_form_is_in_italian(self):
        labels = {str(field.label)
                  for field in CreateLocationForm.base_fields.values()}
        self.assertIn("Nome della sede", labels)
        self.assertFalse({x for x in labels if "name" in x.lower()})

    def test_css_sizes_keep_the_decimal_point(self):
        user, company = make_company()
        anna = make_staff(company, "Anna", weekly_hours=38)
        today = timezone.localdate(timezone=company.tz)
        for index, hours in enumerate((7, 5, 8)):
            day = services.monday_of(today) + timedelta(days=index)
            start = dt(day.year, day.month, day.day, 9, 15)
            make_shift(company, anna, start, start + timedelta(hours=hours))
        self.client.force_login(user)
        monday = services.monday_of(today).isoformat()
        for url in (reverse("smd-dash:profile-view"),
                    f"{reverse('scheduling:day-print')}?date={monday}"):
            page = self.client.get(url).content.decode()
            sizes = re.findall(r'style="([^"]*\d[^"]*%[^"]*)"', page)
            self.assertTrue(sizes, url)
            for style in sizes:
                self.assertNotRegex(style, r"(height|width|left|bottom): "
                                           r"\d+,\d")
