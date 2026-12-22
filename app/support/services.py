"""Operazioni sui ticket: apertura, risposte, avvisi."""
import logging

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from app import tasks
from scheduling import notifications
from scheduling.models import Notification

from .models import Ticket, TicketMessage

log = logging.getLogger(__name__)


def _abs(path):
    return f"{settings.SITE_URL}{path}" if settings.SITE_URL else path


def _mail_support(ticket, message, heading):
    """Avvisa l'assistenza (CONTACT_EMAIL) con il testo e il link all'admin."""
    admin_url = _abs(reverse("admin:support_ticket_change", args=[ticket.pk]))
    html = render_to_string("support/email/to_support.html", {
        "ticket": ticket, "message": message, "heading": heading,
        "link": admin_url, "site_url": settings.SITE_URL,
    })
    user = ticket.opened_by
    try:
        tasks.send_html_email.delay(
            f"[Ticket #{ticket.pk}] {ticket.subject}", html,
            settings.DEFAULT_FROM_EMAIL, [settings.CONTACT_EMAIL],
            [user.email] if user and user.email else None,
        )
    except Exception:  # broker spento: il ticket resta salvato
        log.exception("Email ticket %s non accodata", ticket.pk)


@transaction.atomic
def open_ticket(user, company, category, subject, body):
    ticket = Ticket.objects.create(
        company=company, opened_by=user, category=category,
        subject=subject.strip(),
    )
    message = TicketMessage.objects.create(
        ticket=ticket, author=user, body=body.strip()
    )
    transaction.on_commit(
        lambda: _mail_support(ticket, message, "Nuovo ticket")
    )
    return ticket


@transaction.atomic
def owner_reply(ticket, user, body):
    """Messaggio del titolare: un ticket chiuso si riapre."""
    message = TicketMessage.objects.create(
        ticket=ticket, author=user, body=body.strip()
    )
    ticket.status = Ticket.OPEN
    ticket.closed_at = None
    ticket.save()
    transaction.on_commit(
        lambda: _mail_support(ticket, message, "Nuovo messaggio")
    )
    return message


def close(ticket):
    ticket.status = Ticket.CLOSED
    ticket.closed_at = timezone.now()
    ticket.save()


def reopen(ticket):
    ticket.status = Ticket.OPEN
    ticket.closed_at = None
    ticket.save()


def support_replied(ticket, message):
    """L'assistenza ha risposto: stato aggiornato e avviso al titolare."""
    if ticket.status != Ticket.CLOSED:
        ticket.status = Ticket.ANSWERED
        ticket.save()
    notifications.notify(
        notifications.owner_user(ticket.company), ticket.company,
        Notification.DECISION,
        f"Risposta al ticket #{ticket.pk}",
        message.body[:300],
        reverse("support:detail", args=[ticket.pk]),
    )
