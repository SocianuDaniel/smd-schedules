from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from dash import throttle


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("smd-dash:user-login")

    def tearDown(self):
        cache.clear()

    def attempt(self, ip="1.2.3.4"):
        return self.client.post(
            self.url, {"username": "x@x.it", "password": "no"},
            REMOTE_ADDR=ip)

    def test_blocks_after_too_many_failures(self):
        for _ in range(throttle.MAX_FAILURES):
            self.assertEqual(self.attempt().status_code, 200)
        response = self.attempt()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Troppi tentativi", status_code=429)

    def test_other_ip_is_not_blocked(self):
        for _ in range(throttle.MAX_FAILURES):
            self.attempt()
        self.assertEqual(self.attempt(ip="9.9.9.9").status_code, 200)

    def test_get_page_still_opens(self):
        for _ in range(throttle.MAX_FAILURES + 1):
            self.attempt()
        self.assertEqual(self.client.get(self.url).status_code, 200)


class AdminUrlTests(TestCase):
    def test_admin_lives_at_configured_url(self):
        from django.conf import settings
        response = self.client.get("/" + settings.ADMIN_URL)
        self.assertEqual(response.status_code, 302)  # verso il login admin


class CaptchaWidgetTests(TestCase):
    def test_widget_keeps_the_google_class(self):
        for name in ("smd-dash:user-password-reset", "owner:register"):
            page = self.client.get(reverse(name))
            self.assertContains(page, 'class="g-recaptcha"', msg_prefix=name)
