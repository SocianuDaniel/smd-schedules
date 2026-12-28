from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from scheduling.models import Notification
from scheduling.tests.helpers import PASSWORD, make_company, make_staff

from .models import Ticket, TicketMessage


@override_settings(CONTACT_EMAIL="info@bacheko.it")
class TicketFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.company = make_company()
        self.client.force_login(self.owner)

    def open(self, **extra):
        data = {"category": "problem", "subject": "Non vedo i turni",
                "body": "Dopo la conferma <b>niente</b>."}
        data.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("support:new"), data)

    def test_open_ticket_and_email_support(self):
        resp = self.open()
        ticket = Ticket.objects.get()
        self.assertRedirects(resp, ticket.get_absolute_url())
        self.assertEqual(ticket.company, self.company)
        self.assertEqual(ticket.status, Ticket.OPEN)
        self.assertEqual(ticket.messages.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["info@bacheko.it"])
        self.assertEqual(msg.reply_to, [self.owner.email])
        self.assertIn(f"[Ticket #{ticket.pk}]", msg.subject)
        self.assertIn("&lt;b&gt;niente&lt;/b&gt;", msg.alternatives[0][0])

    def test_list_and_detail(self):
        self.open()
        t = Ticket.objects.get()
        self.assertContains(self.client.get(reverse("support:list")),
                            "Non vedo i turni")
        page = self.client.get(t.get_absolute_url())
        self.assertContains(page, "&lt;b&gt;niente&lt;/b&gt;")

    def test_validation(self):
        resp = self.open(subject="")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_owner_reply_reopens_closed_ticket(self):
        self.open()
        t = Ticket.objects.get()
        self.client.post(reverse("support:close", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.status, Ticket.CLOSED)
        self.assertIsNotNone(t.closed_at)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(t.get_absolute_url(), {"body": "Ancora niente"})
        t.refresh_from_db()
        self.assertEqual(t.status, Ticket.OPEN)
        self.assertIsNone(t.closed_at)
        self.assertEqual(t.messages.count(), 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_reopen_button(self):
        self.open()
        t = Ticket.objects.get()
        self.client.post(reverse("support:close", args=[t.pk]))
        self.client.post(reverse("support:reopen", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.status, Ticket.OPEN)

    def test_close_requires_post(self):
        self.open()
        t = Ticket.objects.get()
        resp = self.client.get(reverse("support:close", args=[t.pk]))
        self.assertEqual(resp.status_code, 405)

    def test_new_ticket_rate_limit(self):
        for _ in range(5):
            self.open()
        resp = self.open()
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "riprova tra un&#x27;ora")
        self.assertEqual(Ticket.objects.count(), 5)


class TicketIsolationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.company = make_company()
        self.other, self.other_company = make_company(
            email="b@example.com", name="Azienda B")
        self.ticket = Ticket.objects.create(
            company=self.other_company, opened_by=self.other,
            subject="Segreto")
        TicketMessage.objects.create(ticket=self.ticket, author=self.other,
                                     body="riservato")
        self.client.force_login(self.owner)

    def test_cannot_see_or_touch_other_company_ticket(self):
        for name, post in (("detail", False), ("close", True),
                           ("reopen", True)):
            url = reverse(f"support:{name}", args=[self.ticket.pk])
            resp = self.client.post(url, {"body": "x"}) if post \
                else self.client.get(url)
            self.assertEqual(resp.status_code, 404, name)
        self.assertNotContains(self.client.get(reverse("support:list")),
                               "Segreto")

    def test_anonymous_is_redirected(self):
        self.client.logout()
        resp = self.client.get(reverse("support:list"))
        self.assertEqual(resp.status_code, 302)

    def test_employee_cannot_open_tickets(self):
        staff = make_staff(self.company, "Anna")
        user = get_user_model().objects.create_user(
            email="anna@example.com", password=PASSWORD, is_active=True)
        staff.user = user
        staff.save()
        self.client.force_login(user)
        resp = self.client.get(reverse("support:list"))
        self.assertEqual(resp.status_code, 302)


@override_settings(CONTACT_EMAIL="info@bacheko.it")
class SupportReplyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.company = make_company()
        self.ticket = Ticket.objects.create(
            company=self.company, opened_by=self.owner, subject="Aiuto")
        TicketMessage.objects.create(ticket=self.ticket, author=self.owner,
                                     body="Come faccio?")
        self.admin = get_user_model().objects.create_superuser(
            email="admin@example.com", password=PASSWORD)
        self.client.force_login(self.admin)

    def reply(self, body="Fai così"):
        url = reverse("admin:support_ticket_change", args=[self.ticket.pk])
        with self.captureOnCommitCallbacks(execute=True):
            return self._post(url, body)

    def _post(self, url, body):
        return self.client.post(url, {
            "subject": self.ticket.subject,
            "status": Ticket.OPEN, "category": self.ticket.category,
            "messages-TOTAL_FORMS": "2", "messages-INITIAL_FORMS": "1",
            "messages-MIN_NUM_FORMS": "0", "messages-MAX_NUM_FORMS": "1000",
            "messages-0-id": self.ticket.messages.first().pk,
            "messages-0-ticket": self.ticket.pk,
            "messages-1-id": "", "messages-1-ticket": self.ticket.pk,
            "messages-1-body": body,
        })

    def test_admin_reply_notifies_owner(self):
        resp = self.reply()
        self.assertEqual(resp.status_code, 302, getattr(resp, "context", None)
                         and resp.context["adminform"].form.errors)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.ANSWERED)
        last = self.ticket.messages.last()
        self.assertTrue(last.from_support)
        self.assertEqual(last.author, self.admin)
        note = Notification.objects.get(user=self.owner)
        self.assertIn(str(self.ticket.pk), note.title)
        self.assertEqual(note.url, self.ticket.get_absolute_url())
        self.assertTrue(any(self.owner.email in m.to for m in mail.outbox))

    def test_owner_sees_support_reply(self):
        self.reply("Risposta dell'assistenza")
        self.client.force_login(self.owner)
        page = self.client.get(self.ticket.get_absolute_url())
        self.assertContains(page, "Assistenza Bacheko")
        self.assertContains(page, "Risposta dell&#x27;assistenza")

    def test_empty_reply_changes_nothing(self):
        self.reply(body="")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.OPEN)
        self.assertEqual(self.ticket.messages.count(), 1)


class MenuTests(TestCase):
    def test_owner_menu_has_support_link(self):
        owner, _ = make_company()
        self.client.force_login(owner)
        self.assertContains(self.client.get(reverse("scheduling:week")),
                            reverse("support:list"))
