from django.test import TestCase
from django.urls import reverse


class CookieTests(TestCase):
    def test_banner_and_no_external_services_by_default(self):
        page = self.client.get(reverse("home:home"))
        self.assertContains(page, 'id="cookie-banner"')
        self.assertNotContains(page, "fonts.googleapis.com")
        self.assertNotContains(page, "kit.fontawesome.com")
        self.assertNotContains(page, "recaptcha")

    def test_only_essential_choice(self):
        self.client.cookies["smd_cookie_consent"] = "essential"
        page = self.client.get(reverse("home:home"))
        self.assertNotContains(page, 'id="cookie-banner"')
        self.assertNotContains(page, "fonts.googleapis.com")

    def test_all_choice_loads_external_services(self):
        self.client.cookies["smd_cookie_consent"] = "all"
        page = self.client.get(reverse("home:home"))
        self.assertNotContains(page, 'id="cookie-banner"')
        self.assertContains(page, "fonts.googleapis.com")
        self.assertContains(page, "kit.fontawesome.com")

    def test_invalid_value_is_ignored(self):
        self.client.cookies["smd_cookie_consent"] = "boh"
        page = self.client.get(reverse("home:home"))
        self.assertContains(page, 'id="cookie-banner"')
        self.assertNotContains(page, "fonts.googleapis.com")

    def test_recaptcha_only_on_login_and_register(self):
        for name in ("smd-dash:user-login", "owner:register"):
            self.assertContains(
                self.client.get(reverse(name)), "recaptcha/enterprise.js"
            )

    def test_policy_page(self):
        page = self.client.get(reverse("home:cookies"))
        self.assertContains(page, "sessionid")
        self.assertContains(page, "Google Fonts")
