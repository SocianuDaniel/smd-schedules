from django.test import TestCase, override_settings
from django.urls import reverse

from scheduling.tests.helpers import make_company


@override_settings(SITE_URL="https://bacheko.it")
class SeoTests(TestCase):
    def test_robots_txt(self):
        resp = self.client.get("/robots.txt")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"].split(";")[0], "text/plain")
        text = resp.content.decode()
        self.assertIn("Disallow: /dash/", text)
        self.assertIn("Disallow: /schedule/", text)
        self.assertIn("Sitemap: https://bacheko.it/sitemap.xml", text)

    def test_robots_does_not_reveal_admin_url(self):
        from django.conf import settings
        text = self.client.get("/robots.txt").content.decode()
        self.assertNotIn(settings.ADMIN_URL.strip("/"), text)

    def test_sitemap_lists_public_pages_only(self):
        resp = self.client.get("/sitemap.xml")
        self.assertEqual(resp["Content-Type"].split(";")[0],
                         "application/xml")
        text = resp.content.decode()
        for path in ("/", "/demo/", "/chi-siamo/", "/privacy/",
                     "/owner/register/"):
            self.assertIn(f"<loc>https://bacheko.it{path}</loc>", text)
        self.assertNotIn("/dash/", text)
        self.assertNotIn("/schedule/", text)

    def test_public_pages_are_indexable_with_description(self):
        for name in ("home:home", "home:demo", "home:about",
                     "home:privacy", "owner:register"):
            page = self.client.get(reverse(name))
            self.assertContains(page, 'content="index, follow"', msg_prefix=name)
            self.assertContains(page, 'name="description"', msg_prefix=name)
            self.assertContains(page, 'rel="canonical"', msg_prefix=name)

    def test_login_and_private_pages_are_noindex(self):
        self.assertContains(self.client.get(reverse("smd-dash:user-login")),
                            'content="noindex, nofollow"')
        owner, _ = make_company()
        self.client.force_login(owner)
        self.assertContains(self.client.get(reverse("scheduling:week")),
                            'content="noindex, nofollow"')

    def test_canonical_uses_main_domain(self):
        page = self.client.get(reverse("home:demo"), HTTP_HOST="testserver")
        self.assertContains(
            page, '<link rel="canonical" href="https://bacheko.it/demo/">')


class SelfHostedAssetsTests(TestCase):
    def test_bootstrap_is_served_by_the_site_not_a_cdn(self):
        page = self.client.get("/")
        self.assertContains(page, "home/vendor/bootstrap/bootstrap.min.css")
        self.assertContains(
            page, "home/vendor/bootstrap/bootstrap.bundle.min.js"
        )
        self.assertNotContains(page, "cdn.jsdelivr.net")
        self.assertNotIn(
            "cdn.jsdelivr.net", page["Content-Security-Policy"]
        )


class BrandTests(TestCase):
    def test_logo_and_icons_are_served_with_the_site(self):
        page = self.client.get("/")
        self.assertContains(page, "home/img/logo-mark.svg")
        self.assertContains(page, "home/img/favicon.svg")
        self.assertContains(page, "home/img/apple-touch-icon.png")

    def test_about_page_is_linked_and_shows_the_contact(self):
        page = self.client.get("/")
        self.assertContains(page, 'href="/chi-siamo/"')
        about = self.client.get("/chi-siamo/")
        self.assertContains(about, "Chi siamo")
        self.assertContains(about, "mailto:")

    @override_settings(LEGAL_NAME="Rossi Srl", LEGAL_ADDRESS="Via Roma 1",
                       LEGAL_VAT="IT123")
    def test_about_page_shows_the_team_and_never_the_address(self):
        about = self.client.get("/chi-siamo/")
        self.assertContains(about, "Team Bacheko")
        self.assertNotContains(about, "Via Roma 1")
        self.assertNotContains(about, "Rossi Srl")
        self.assertNotContains(about, "IT123")
