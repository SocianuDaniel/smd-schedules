import re

from django.test import TestCase, override_settings
from django.urls import reverse


class CSPTests(TestCase):
    def policy(self, response):
        return response["Content-Security-Policy"]

    def test_script_src_has_nonce_and_no_unsafe_inline(self):
        page = self.client.get(reverse("home:home"))
        policy = self.policy(page)
        script_src = re.search(r"script-src ([^;]*)", policy).group(1)
        self.assertNotIn("unsafe-inline", script_src)
        nonce = re.search(r"'nonce-([^']+)'", script_src).group(1)
        self.assertIn(f'nonce="{nonce}"', page.content.decode())

    def test_nonce_changes_every_request(self):
        first = self.policy(self.client.get(reverse("home:home")))
        second = self.policy(self.client.get(reverse("home:home")))
        self.assertNotEqual(first, second)

    def test_inline_scripts_carry_the_nonce(self):
        for name in ("home:home", "home:cookies", "owner:register",
                     "smd-dash:user-login"):
            html = self.client.get(reverse(name)).content.decode()
            for tag in re.findall(r"<script\b[^>]*>", html):
                if "src=" in tag:
                    continue
                self.assertIn("nonce=", tag, f"{name}: {tag}")

    def test_no_inline_handlers_in_templates(self):
        import pathlib
        bad = []
        root = pathlib.Path(__file__).resolve().parents[2]
        for path in root.rglob("templates/**/*.html"):
            if re.search(r"\son(click|change|submit|load)=", path.read_text()):
                bad.append(str(path))
        self.assertEqual(bad, [])

    @override_settings(CSP_REPORT_ONLY=True)
    def test_report_only_mode(self):
        page = self.client.get(reverse("home:home"))
        self.assertIn("Content-Security-Policy-Report-Only", page)
        self.assertNotIn("Content-Security-Policy", page)
