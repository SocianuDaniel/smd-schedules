from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse


def _post(client, **extra):
    data = {"name": "Mario", "email": "mario@example.com",
            "company": "Bar Sole", "message": "Vorrei una demo <b>x</b>",
            "contact_ref": "", "g-recaptcha-response": "ok"}
    data.update(extra)
    return client.post(reverse("home:demo"), data)


@override_settings(CONTACT_EMAIL="info@bacheko.it")
class DemoPageTests(TestCase):
    def setUp(self):
        cache.clear()
        p = mock.patch(
            "django_recaptcha.fields.ReCaptchaField.validate",
            lambda self, value: None,
        )
        p.start()
        self.addCleanup(p.stop)

    def test_page_shows_guide_and_contact(self):
        page = self.client.get(reverse("home:demo"))
        self.assertContains(page, "info@bacheko.it")
        self.assertContains(page, 'id="contratti"')
        self.assertContains(page, 'id="contatti"')
        self.assertContains(page, 'class="g-recaptcha"')

    def test_footer_links_to_demo(self):
        page = self.client.get(reverse("home:home"))
        self.assertContains(page, reverse("home:demo") + "#contatti")

    def test_valid_request_is_emailed(self):
        resp = _post(self.client)
        self.assertRedirects(resp, reverse("home:demo"))
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["info@bacheko.it"])
        self.assertEqual(msg.reply_to, ["mario@example.com"])
        self.assertIn("Mario", msg.subject)
        # il testo dell'utente e' escapato nell'HTML
        self.assertNotIn("<b>x</b>", msg.alternatives[0][0])
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", msg.alternatives[0][0])

    def test_honeypot_blocks_bots(self):
        _post(self.client, contact_ref="http://spam")
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_email_is_rejected(self):
        resp = _post(self.client, email="no")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_rate_limit(self):
        for _ in range(5):
            _post(self.client)
        resp = _post(self.client)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "troppe richieste")
        self.assertEqual(len(mail.outbox), 5)


@override_settings(LEGAL_NAME="Mario Rossi", LEGAL_ADDRESS="Via Roma 1, Milano",
                   CONTACT_EMAIL="info@bacheko.it")
class PrivacyPageTests(TestCase):
    def test_privacy_page(self):
        page = self.client.get(reverse("home:privacy"))
        self.assertContains(page, "Mario Rossi")
        self.assertContains(page, "Via Roma 1, Milano")
        self.assertContains(page, "info@bacheko.it")
        self.assertContains(page, "art. 28")

    def test_links_to_privacy(self):
        priv = reverse("home:privacy")
        self.assertContains(self.client.get(reverse("home:home")), priv)
        self.assertContains(self.client.get(reverse("owner:register")), priv)
        self.assertContains(self.client.get(reverse("home:demo")), priv)

    @override_settings(LEGAL_NAME="", LEGAL_ADDRESS="", LEGAL_VAT="")
    def test_works_without_legal_details(self):
        self.assertEqual(
            self.client.get(reverse("home:privacy")).status_code, 200)


class ErrorVisibilityTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_errors_are_shown_in_a_summary(self):
        resp = _post(self.client, email="no", **{"g-recaptcha-response": ""})
        self.assertContains(resp, "Non è stato possibile inviare")
        self.assertContains(resp, "Captcha")
        self.assertContains(resp, "Email")

    def test_honeypot_error_is_visible_not_silent(self):
        with mock.patch("django_recaptcha.fields.ReCaptchaField.validate",
                        lambda self, value: None):
            resp = _post(self.client, contact_ref="x")
        self.assertContains(resp, "Controllo anti-spam")


class LandingAboutTests(TestCase):
    def test_landing_has_about_section(self):
        page = self.client.get(reverse("home:home"))
        self.assertContains(page, 'id="chi-siamo"')
        self.assertContains(page, "ristorazione e nel retail")
        self.assertContains(page, reverse("home:demo") + "#contatti")
