"""Avvisi in app (campanella) e per email, tra titolare e dipendenti."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from app import tasks

from .models import Notification, TimeOffRequest

log = logging.getLogger(__name__)


def absolute(path):
    return f"{settings.SITE_URL}{path}" if path else settings.SITE_URL


def _send_email(user, company, title, body, url):
    message = render_to_string("scheduling/email/notification.html", {
        "company": company, "title": title, "body": body,
        "link": absolute(url) if settings.SITE_URL else "",
    })
    try:
        tasks.send_html_email.delay(
            f"{company.name}: {title}", message,
            settings.DEFAULT_FROM_EMAIL, [user.email],
        )
    except Exception:  # broker spento: l'avviso in app resta comunque
        log.exception("Email di notifica non accodata per %s", user.pk)


def notify(user, company, kind, title, body="", url="", email=True):
    """Crea l'avviso e, se la persona ha un'email, la manda dopo il commit."""
    if user is None or not user.is_active:
        return None
    item = Notification.objects.create(
        company=company, user=user, kind=kind, title=title[:200],
        body=body[:500], url=url[:300],
    )
    if email and user.email:
        transaction.on_commit(
            lambda: _send_email(user, company, title, body, url)
        )
    return item


def owner_user(company):
    return company.owner.user


def staff_user(person):
    """Account del dipendente, se ha gia' scelto la password."""
    user = person.user
    if user is not None and user.has_usable_password():
        return user
    return None


# --- richieste -----------------------------------------------------------

def request_created(item):
    """Un dipendente ha fatto una richiesta: avvisa il titolare."""
    notify(
        owner_user(item.company), item.company, Notification.REQUEST,
        f"Nuova richiesta di {item.staff}",
        f"{item.kind_label} · {item.period}"
        + (f" · {item.note}" if item.note else ""),
        reverse("scheduling:requests"),
    )


def request_decided(item, cancelled_shifts=0, by_owner_entry=False):
    """Il titolare ha deciso o ha inserito la richiesta: avvisa la persona."""
    user = staff_user(item.staff)
    if user is None:
        return
    status = item.status
    if by_owner_entry:
        title = f"Il titolare ha registrato: {item.kind_label}"
    elif status == TimeOffRequest.APPROVED:
        title = f"Richiesta approvata: {item.kind_label}"
    elif status == TimeOffRequest.REJECTED:
        title = f"Richiesta rifiutata: {item.kind_label}"
    else:
        title = f"Richiesta annullata: {item.kind_label}"
    body = item.period
    if item.decision_note:
        body += f" · {item.decision_note}"
    if cancelled_shifts and status == TimeOffRequest.APPROVED:
        body += " · I tuoi turni di quei giorni sono stati tolti."
    notify(user, item.company, Notification.DECISION, title, body,
           reverse("scheduling:me"))


# --- orari ---------------------------------------------------------------

def schedule_changed(company, person, day):
    """Gli orari di una persona sono cambiati: un solo avviso non letto per
    settimana, cosi' le modifiche ripetute non riempiono la casella."""
    user = staff_user(person)
    if user is None:
        return
    today = timezone.localdate(timezone=company.tz)
    if day < today:
        return
    monday = day - timedelta(days=day.weekday())
    url = f"{reverse('scheduling:me')}?week={monday:%Y-%m-%d}"
    title = f"Orari aggiornati: settimana dal {monday:%d/%m}"
    existing = Notification.objects.filter(
        user=user, kind=Notification.SCHEDULE, url=url, read_at__isnull=True
    ).first()
    if existing:
        existing.created = timezone.now()
        existing.save(update_fields=["created"])
        return
    notify(user, company, Notification.SCHEDULE, title,
           "Controlla i tuoi turni.", url)
