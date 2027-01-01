"""Esportazione dei dati personali e cancellazione dell'account (GDPR)."""
import json
from datetime import timedelta

from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from app import tasks
from django.conf import settings

from core.models import Location, Owner, User
from scheduling import models as sm
from support.models import Ticket, TicketMessage

# Campi dell'account che non escono mai dall'esportazione.
USER_EXCLUDE = {"password", "is_superuser", "is_staff"}


def _rows(queryset):
    return [
        dict(pk=o["pk"], **o["fields"])
        for o in json.loads(serializers.serialize(
            "json", queryset, cls=DjangoJSONEncoder))
    ]


def _user_data(user):
    fields = [f.name for f in User._meta.concrete_fields
              if f.name not in USER_EXCLUDE]
    return json.loads(json.dumps(
        {name: getattr(user, name) for name in fields},
        cls=DjangoJSONEncoder, default=str,
    ))


def _envelope(kind, user, data):
    return {
        "esportato_il": timezone.now().isoformat(),
        "servizio": "Bacheko",
        "tipo": kind,
        "account": _user_data(user),
        **data,
    }


def export_owner(user, company):
    """Tutto ciò che riguarda l'account del titolare e la sua azienda."""
    owner = company.owner
    c = {"company": company}
    return _envelope("titolare", user, {
        "azienda": _rows(sm.Company.objects.filter(pk=company.pk))[0],
        "sedi": _rows(Location.objects.filter(owner=owner)),
        "dipendenti": _rows(sm.StaffMember.objects.filter(**c)),
        "contratti": _rows(sm.Contract.objects.filter(**c)),
        "mansioni": _rows(sm.Task.objects.filter(**c)),
        "turni": _rows(sm.WorkShift.objects.filter(**c)),
        "giorni_di_riposo_e_assenze": _rows(sm.DayOff.objects.filter(**c)),
        "richieste_ferie_permessi": _rows(
            sm.TimeOffRequest.objects.filter(**c)),
        "saldi_ferie": _rows(sm.LeaveBalance.objects.filter(**c)),
        "turni_da_riassegnare": _rows(
            sm.ShiftToReassign.objects.filter(**c)),
        "orari_di_apertura": _rows(sm.DayHours.objects.filter(**c)),
        "template_giornata": _rows(sm.DayTemplate.objects.filter(**c)),
        "template_righe": _rows(
            sm.TemplateSlot.objects.filter(template__company=company)),
        "scambi_turno": _rows(sm.ShiftSwap.objects.filter(**c)),
        "giorni_confermati": _rows(sm.DayConfirmation.objects.filter(**c)),
        "registro_pianificazione": _rows(sm.ScheduleLog.objects.filter(**c)),
        "notifiche": _rows(sm.Notification.objects.filter(user=user)),
        "ticket": _rows(Ticket.objects.filter(**c)),
        "messaggi_ticket": _rows(
            TicketMessage.objects.filter(ticket__company=company)),
    })


def export_staff(user, person):
    """I dati di un dipendente: solo i suoi."""
    p = {"staff": person}
    return _envelope("dipendente", user, {
        "azienda": person.company.name,
        "scheda": _rows(sm.StaffMember.objects.filter(pk=person.pk))[0],
        "contratti": _rows(sm.Contract.objects.filter(**p)),
        "turni": _rows(sm.WorkShift.objects.filter(**p)),
        "giorni_di_riposo_e_assenze": _rows(sm.DayOff.objects.filter(**p)),
        "richieste_ferie_permessi": _rows(
            sm.TimeOffRequest.objects.filter(**p)),
        "saldi_ferie": _rows(sm.LeaveBalance.objects.filter(**p)),
        "scambi_turno": _rows(
            sm.ShiftSwap.objects.filter(requester=person)
            | sm.ShiftSwap.objects.filter(colleague=person)),
        "notifiche": _rows(sm.Notification.objects.filter(user=user)),
    })


GRACE_DAYS = 7


def deletion_date(company):
    """Quando l'account verra' eliminato, o None se non e' in programma."""
    if company is None or company.deletion_requested_at is None:
        return None
    return company.deletion_requested_at + timedelta(days=GRACE_DAYS)


def request_deletion(user, company):
    """Programma l'eliminazione: l'account resta usabile e si puo' annullare
    fino alla scadenza del periodo di ripensamento."""
    if company.deletion_requested_at is not None:
        return deletion_date(company)
    company.deletion_requested_at = timezone.now()
    company.save(update_fields=["deletion_requested_at"])
    when = deletion_date(company)
    transaction.on_commit(lambda: _scheduled(user.email, company.name, when))
    return when


def cancel_deletion(company):
    company.deletion_requested_at = None
    company.save(update_fields=["deletion_requested_at"])


def purge_due(now=None):
    """Elimina gli account il cui periodo di ripensamento e' finito.
    Ritorna quanti ne ha eliminati."""
    now = now or timezone.now()
    limit = now - timedelta(days=GRACE_DAYS)
    done = 0
    for company in sm.Company.objects.filter(
            deletion_requested_at__isnull=False,
            deletion_requested_at__lte=limit).select_related("owner__user"):
        delete_owner_account(company.owner.user, company)
        done += 1
    return done


def can_delete(user):
    """Gli account amministratore non si eliminano da qui."""
    return not (user.is_superuser or user.is_staff)


@transaction.atomic
def delete_owner_account(user, company):
    """Elimina titolare, azienda e tutto ciò che ne dipende, compresi gli
    accessi dei suoi dipendenti. Ritorna l'email a cui scrivere la conferma."""
    email = user.email
    name = company.name
    staff_users = list(User.objects.filter(
        staff_profile__company=company).exclude(pk=user.pk))
    # I turni proteggono le sedi dalla cancellazione: vanno via per primi
    # (e con loro gli scambi che li riguardano).
    consultants = list(User.objects.filter(
        consultant_accesses__company=company).exclude(pk=user.pk))
    sm.WorkShift.objects.filter(company=company).delete()
    for staff_user in staff_users:
        staff_user.delete()
    user.delete()  # Owner, Company, sedi, turni... a cascata
    # I consulenti che seguivano solo questa azienda non hanno piu' motivo
    # di avere un account; gli altri restano.
    for adviser in consultants:
        if not (adviser.consultant_accesses.exists()
                or hasattr(adviser, "staff_profile")
                or Owner.objects.filter(user=adviser).exists()):
            adviser.delete()
    transaction.on_commit(lambda: _goodbye(email, name))
    return email


def _scheduled(email, name, when):
    if not email:
        return
    html = render_to_string("dash/email/account_deletion_scheduled.html", {
        "company_name": name, "when": timezone.localtime(when),
        "days": GRACE_DAYS, "site_url": settings.SITE_URL,
        "contact_email": settings.CONTACT_EMAIL,
    })
    try:
        tasks.send_html_email.delay(
            "Eliminazione del tuo account Bacheko programmata", html,
            settings.DEFAULT_FROM_EMAIL, [email],
        )
    except Exception:  # broker spento: la richiesta resta valida
        pass


def _goodbye(email, name):
    if not email:
        return
    html = render_to_string("dash/email/account_deleted.html", {
        "company_name": name, "site_url": settings.SITE_URL,
        "contact_email": settings.CONTACT_EMAIL,
    })
    try:
        tasks.send_html_email.delay(
            "Il tuo account Bacheko è stato eliminato", html,
            settings.DEFAULT_FROM_EMAIL, [email],
        )
    except Exception:  # broker spento: la cancellazione resta valida
        pass
