from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import TestCase


class AccountEmailTests(TestCase):
    def render(self, name, **extra):
        user = get_user_model().objects.create_user(
            email="a@example.com", password="x12345678")
        ctx = {"user": user, "domain": "esempio.it", "port": "",
               "protocol": "https", "uid": "MQ", "token": "abc-123"}
        ctx.update(extra)
        return render_to_string("registration/" + name, ctx)

    def test_activation_has_https_link(self):
        html = self.render("account_activation_email.html")
        self.assertIn("https://esempio.it/", html)
        self.assertIn("/MQ/abc-123", html)
        self.assertIn("Attiva il mio account", html)
        self.assertNotIn("{{", html)

    def test_reset_has_link_and_no_escaping(self):
        html = self.render("my_password_reset_email.html")
        self.assertIn("https://esempio.it/", html)
        self.assertIn("abc-123", html)
        self.assertNotIn("&amp;", html)

    def test_complete_points_to_login(self):
        html = self.render("activation_complete_email.html")
        self.assertIn("https://esempio.it/", html)
        self.assertIn("Il tuo account è attivo", html)

    def test_port_is_used_in_development(self):
        html = self.render("account_activation_email.html",
                           protocol="http", port=":8000", domain="localhost")
        self.assertIn("http://localhost:8000/", html)
