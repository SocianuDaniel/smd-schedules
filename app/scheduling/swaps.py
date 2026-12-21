"""Scambi e cessioni di turni tra colleghi.

Percorso: il dipendente propone, il collega accetta o rifiuta, il titolare
approva. Solo con l'approvazione i turni cambiano persona.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import notifications, publishing, services
from .models import ShiftSwap, StaffMember, WEEKDAY_SHORT, WorkShift


class SwapError(Exception):
    """Operazione non possibile: il testo e' pronto da mostrare."""


def label(shift, tz):
    start = shift.start_at.astimezone(tz)
    end = shift.end_at.astimezone(tz)
    text = (
        f"{WEEKDAY_SHORT[start.weekday()]} {start:%d/%m} "
        f"{start:%H:%M}–{end:%H:%M}"
    )
    if shift.task_id:
        text += f" · {shift.task.name}"
    return text


def colleagues(company, person):
    """Colleghi che possono ricevere una proposta: attivi e con un
    account, cosi' possono rispondere."""
    return [
        other for other in company.staff.filter(is_active=True)
        .exclude(pk=person.pk).select_related("user")
        if notifications.staff_user(other) is not None
    ]


def future_shifts(person, now=None):
    """Turni futuri della persona nei giorni confermati."""
    now = now or timezone.now()
    found = person.shifts.filter(start_at__gt=now).select_related(
        "location", "task"
    ).order_by("start_at")
    return publishing.visible(person.company, found)


def _busy(shift):
    return ShiftSwap.objects.filter(
        status__in=ShiftSwap.OPEN
    ).filter(shift=shift) | ShiftSwap.objects.filter(
        status__in=ShiftSwap.OPEN, colleague_shift=shift
    )


def create(company, requester, colleague, kind, shift, colleague_shift=None,
           message=""):
    now = timezone.now()
    if kind not in (ShiftSwap.GIVE, ShiftSwap.SWAP):
        raise SwapError("Tipo di richiesta non valido.")
    if colleague.company_id != company.pk or not colleague.is_active:
        raise SwapError("Collega non valido.")
    if colleague.pk == requester.pk:
        raise SwapError("Scegli un altro collega.")
    if notifications.staff_user(colleague) is None:
        raise SwapError("Questo collega non ha ancora un account.")
    if shift.staff_id != requester.pk or shift.start_at <= now:
        raise SwapError("Il turno scelto non e' valido.")
    if _busy(shift).exists():
        raise SwapError("Per questo turno c'e' gia' una proposta aperta.")
    if kind == ShiftSwap.SWAP:
        if (
            colleague_shift is None
            or colleague_shift.staff_id != colleague.pk
            or colleague_shift.start_at <= now
        ):
            raise SwapError("Scegli un turno del collega da scambiare.")
        if _busy(colleague_shift).exists():
            raise SwapError(
                "Il turno del collega ha gia' una proposta aperta."
            )
    else:
        colleague_shift = None
    swap = ShiftSwap.objects.create(
        company=company, requester=requester, colleague=colleague,
        kind=kind, shift=shift, colleague_shift=colleague_shift,
        message=message.strip()[:255],
    )
    notifications.swap_proposed(swap)
    return swap


def respond(swap, person, accept):
    """Il collega risponde alla proposta."""
    if swap.colleague_id != person.pk or (
        swap.status != ShiftSwap.WAITING_COLLEAGUE
    ):
        raise SwapError("Questa proposta non e' piu' in attesa.")
    swap.status = (
        ShiftSwap.WAITING_OWNER if accept else ShiftSwap.DECLINED
    )
    if not accept:
        swap.decided_at = timezone.now()
    swap.save(update_fields=["status", "decided_at"])
    notifications.swap_answered(swap, accept)
    return swap


def cancel(swap, person):
    if swap.requester_id != person.pk or not swap.is_open:
        raise SwapError("Questa proposta non si puo' annullare.")
    swap.status = ShiftSwap.CANCELLED
    swap.decided_at = timezone.now()
    swap.save(update_fields=["status", "decided_at"])
    notifications.swap_cancelled(swap)
    return swap


def problems(swap, now=None):
    """Motivi per cui lo scambio non e' piu' eseguibile (lista vuota = ok)."""
    now = now or timezone.now()
    found = []
    shift = WorkShift.objects.filter(pk=swap.shift_id).first()
    other = (
        WorkShift.objects.filter(pk=swap.colleague_shift_id).first()
        if swap.colleague_shift_id else None
    )
    if shift is None or shift.staff_id != swap.requester_id:
        found.append("Il turno proposto e' cambiato o e' stato tolto.")
    elif shift.start_at <= now:
        found.append("Il turno proposto e' gia' iniziato.")
    if swap.kind == ShiftSwap.SWAP:
        if other is None or other.staff_id != swap.colleague_id:
            found.append("Il turno del collega e' cambiato o e' stato tolto.")
        elif other.start_at <= now:
            found.append("Il turno del collega e' gia' iniziato.")
    return found


def warnings(swap):
    """Avvisi per il titolare (non bloccano): contratti e giorni liberi."""
    tz = swap.company.tz
    found = []
    pairs = [(swap.shift, swap.colleague)]
    if swap.kind == ShiftSwap.SWAP and swap.colleague_shift_id:
        pairs.append((swap.colleague_shift, swap.requester))
    for shift, person in pairs:
        day = services.business_day(shift.start_at, tz)
        contracts = services.contracts_between(swap.company, day, day)
        if services.terms_for_day(contracts.get(person.pk, []), day)[0] \
                is None:
            found.append(
                f"{person} non ha un contratto valido il {day:%d/%m}."
            )
    return found


def approve(swap, note=""):
    """Esegue lo scambio. Solleva SwapError e non cambia nulla se un turno
    non e' piu' valido o se darebbe una sovrapposizione."""
    with transaction.atomic():
        swap = ShiftSwap.objects.select_for_update().get(pk=swap.pk)
        if swap.status != ShiftSwap.WAITING_OWNER:
            raise SwapError("Questa proposta non e' in attesa del titolare.")
        issues = problems(swap)
        if issues:
            raise SwapError(" ".join(issues))

        ids = [swap.shift_id] + (
            [swap.colleague_shift_id] if swap.colleague_shift_id else []
        )
        # Blocca le persone coinvolte, come fa il salvataggio dei turni.
        list(StaffMember.objects.select_for_update().filter(
            pk__in=[swap.requester_id, swap.colleague_id]
        ))
        WorkShift.objects.filter(pk=swap.shift_id).update(
            staff_id=swap.colleague_id
        )
        if swap.colleague_shift_id:
            WorkShift.objects.filter(pk=swap.colleague_shift_id).update(
                staff_id=swap.requester_id
            )
        # Con i turni gia' spostati, i controlli (sovrapposizioni, off)
        # vedono lo stato finale; se falliscono, tutto torna com'era.
        for shift in WorkShift.objects.filter(pk__in=ids):
            try:
                shift.full_clean()
            except ValidationError as error:
                transaction.set_rollback(True)
                raise SwapError(" ".join(error.messages))

        swap.status = ShiftSwap.APPROVED
        swap.decision_note = note.strip()[:255]
        swap.decided_at = timezone.now()
        swap.save(update_fields=["status", "decision_note", "decided_at"])

    notifications.swap_decided(swap, approved=True)
    return swap


def reject(swap, note=""):
    if swap.status != ShiftSwap.WAITING_OWNER:
        raise SwapError("Questa proposta non e' in attesa del titolare.")
    swap.status = ShiftSwap.REJECTED
    swap.decision_note = note.strip()[:255]
    swap.decided_at = timezone.now()
    swap.save(update_fields=["status", "decision_note", "decided_at"])
    notifications.swap_decided(swap, approved=False)
    return swap


def waiting_for_owner(company):
    return company.shift_swaps.filter(
        status=ShiftSwap.WAITING_OWNER
    ).count()


def incoming_count(person):
    return person.swaps_received.filter(
        status=ShiftSwap.WAITING_COLLEAGUE
    ).count()
