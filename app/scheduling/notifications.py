"""Avvisi in app (campanella) e per email, tra titolare e dipendenti."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from app import tasks

from .models import Notification, ShiftSwap, StaffMember, TimeOffRequest

log = logging.getLogger(__name__)


def absolute(path):
    return f"{settings.SITE_URL}{path}" if path else settings.SITE_URL


def _send_email(user, company, title, body, url):
    message = render_to_string("scheduling/email/notification.html", {
        "company": company, "title": title, "body": body,
        "link": absolute(url) if settings.SITE_URL else "",
        "site_url": settings.SITE_URL,
    })
    try:
        tasks.send_html_email.delay(
            f"{company.name}: {title}", message,
            settings.DEFAULT_FROM_EMAIL, [user.email],
        )
    except Exception:  # broker spento: l'avviso in app resta comunque
        log.exception("Email di notifica non accodata per %s", user.pk)


def wants_email(user, company, kind):
    """Il titolare puo' spegnere per tipo le email ai dipendenti e ogni
    dipendente puo' spegnerle del tutto dal suo profilo. Gli avvisi in app
    ci sono comunque."""
    person = StaffMember.objects.filter(company=company, user=user).first()
    if person is None:  # titolare
        return True
    if not person.email_notifications:
        return False
    if kind == Notification.SCHEDULE:
        return company.email_staff_schedule
    if kind == Notification.DECISION:
        return company.email_staff_decisions
    return True


def notify(user, company, kind, title, body="", url="", email=True):
    """Crea l'avviso e, se la persona ha un'email, la manda dopo il commit."""
    if user is None or not user.is_active:
        return None
    item = Notification.objects.create(
        company=company, user=user, kind=kind, title=title[:200],
        body=body[:500], url=url[:300],
    )
    if email and user.email and wants_email(user, company, kind):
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

def deciders(company, person):
    """Chi risponde alle richieste di `person`: il titolare e i preposti
    delle sue sedi."""
    from . import services

    users = [owner_user(company)]
    users += [
        manager.user for manager in services.managers_for(company, person)
    ]
    return users


def request_created(item):
    """Un dipendente ha fatto una richiesta: avvisa chi decide."""
    for user in deciders(item.company, item.staff):
        notify(
            user, item.company, Notification.REQUEST,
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


# --- scambi di turno ------------------------------------------------------

def _swap_text(swap):
    from . import swaps
    tz = swap.company.tz
    text = swaps.label(swap.shift, tz)
    if swap.kind == ShiftSwap.SWAP and swap.colleague_shift_id:
        return f"{text} ⇄ {swaps.label(swap.colleague_shift, tz)}"
    return f"{text} (cessione)"


def swap_proposed(swap):
    """Avvisa il collega che ha ricevuto una proposta."""
    user = staff_user(swap.colleague)
    notify(
        user, swap.company, Notification.REQUEST,
        f"{swap.requester} ti propone uno scambio di turno",
        _swap_text(swap) + (f" · {swap.message}" if swap.message else ""),
        reverse("scheduling:my-swaps"),
    )


def swap_answered(swap, accepted):
    """Il collega ha risposto: avvisa chi ha proposto (e, se accettata,
    il titolare)."""
    user = staff_user(swap.requester)
    if accepted:
        notify(
            user, swap.company, Notification.DECISION,
            f"{swap.colleague} ha accettato lo scambio",
            _swap_text(swap) + " · Ora serve l'approvazione del titolare.",
            reverse("scheduling:my-swaps"),
        )
        for decider in deciders(swap.company, swap.requester):
            notify(
                decider, swap.company, Notification.REQUEST,
                f"Scambio turno da approvare: {swap.requester} e "
                f"{swap.colleague}",
                _swap_text(swap), reverse("scheduling:swaps"),
            )
    else:
        notify(
            user, swap.company, Notification.DECISION,
            f"{swap.colleague} ha rifiutato lo scambio",
            _swap_text(swap), reverse("scheduling:my-swaps"),
        )


def swap_cancelled(swap):
    """Chi proponeva ha annullato: avvisa chi doveva rispondere."""
    if swap.status != ShiftSwap.CANCELLED:
        return
    notify(
        staff_user(swap.colleague), swap.company, Notification.DECISION,
        f"{swap.requester} ha annullato la proposta di scambio",
        _swap_text(swap), reverse("scheduling:my-swaps"),
    )


def swap_decided(swap, approved):
    """Decisione del titolare: avvisa i due colleghi."""
    if approved:
        title = "Scambio turno approvato"
        body = _swap_text(swap) + " · I turni sono stati aggiornati."
    else:
        title = "Scambio turno non approvato"
        body = _swap_text(swap)
        if swap.decision_note:
            body += f" · {swap.decision_note}"
    for person in (swap.requester, swap.colleague):
        notify(
            staff_user(person), swap.company, Notification.DECISION,
            title, body, reverse("scheduling:me"),
        )
