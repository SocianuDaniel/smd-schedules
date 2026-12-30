"""Conferma degli orari: i dipendenti vedono solo i giorni confermati.

La conferma e' per sede e per giorno di lavoro. Chi ha i permessi di
pianificazione (per ora il titolare) conferma e riapre; ogni operazione
finisce nel registro (`ScheduleLog`).
"""
from datetime import timedelta

from django.db import transaction

from . import notifications, services
from .models import DayConfirmation, ScheduleLog


class PublishError(Exception):
    pass


def confirmed_set(company, first_day, last_day):
    """Insieme di (sede, giorno) confermati nel periodo."""
    return set(
        DayConfirmation.objects.filter(
            company=company, date__gte=first_day, date__lte=last_day
        ).values_list("location_id", "date")
    )


def is_confirmed(company, location, day):
    return DayConfirmation.objects.filter(
        company=company, location=location, date=day
    ).exists()


def visible(company, shifts, confirmed=None):
    """Turni (lista) visibili a un dipendente: solo giorni confermati."""
    shifts = list(shifts)
    if not shifts:
        return shifts
    tz = company.tz
    days = [services.business_day(s.start_at, tz) for s in shifts]
    if confirmed is None:
        confirmed = confirmed_set(company, min(days), max(days))
    return [
        shift for shift, day in zip(shifts, days)
        if (shift.location_id, day) in confirmed
    ]


def _log(company, location, day, action, user, note=""):
    ScheduleLog.objects.create(
        company=company, location=location, location_name=location.name,
        date=day, action=action, user=user,
        user_label=(
            getattr(user, "display_name", "") or str(user or "")
        )[:254],
        note=note,
    )


def people_with_shifts(company, location, day):
    start, end = services.day_bounds(day, company.tz)
    return company.staff.filter(
        shifts__location=location, shifts__start_at__gte=start,
        shifts__start_at__lt=end,
    ).distinct()


@transaction.atomic
def confirm(company, location, day, user, note=""):
    """Conferma il giorno e avvisa chi ha dei turni. Restituisce True se
    prima non era confermato."""
    _, created = DayConfirmation.objects.get_or_create(
        company=company, location=location, date=day,
        defaults={"confirmed_by": user},
    )
    if created:
        _log(company, location, day, ScheduleLog.CONFIRM, user, note)
        for person in people_with_shifts(company, location, day):
            notifications.schedule_changed(company, person, day)
    return created


@transaction.atomic
def reopen(company, location, day, user, note=""):
    deleted, _ = DayConfirmation.objects.filter(
        company=company, location=location, date=day
    ).delete()
    if deleted:
        _log(company, location, day, ScheduleLog.REOPEN, user, note)
    return bool(deleted)


def week_days_to_confirm(company, monday, locations=None):
    """(sede, giorno) della settimana con turni e non ancora confermati."""
    tz = company.tz
    start = services.day_bounds(monday, tz)[0]
    end = services.day_bounds(monday + timedelta(days=7), tz)[0]
    confirmed = confirmed_set(company, monday, monday + timedelta(days=6))
    found = {}
    shifts = company.shifts.filter(start_at__gte=start, start_at__lt=end)
    if locations is not None:
        shifts = shifts.filter(location__in=list(locations))
    for shift in shifts.select_related("location"):
        day = services.business_day(shift.start_at, tz)
        if (shift.location_id, day) not in confirmed:
            found[(shift.location_id, day)] = (shift.location, day)
    return sorted(found.values(), key=lambda item: (item[1], item[0].name))


def confirm_week(company, monday, user, locations=None):
    """Conferma tutti i giorni della settimana che hanno turni."""
    count = 0
    for location, day in week_days_to_confirm(company, monday, locations):
        if confirm(company, location, day, user, note="conferma settimana"):
            count += 1
    return count


def reopen_week(company, monday, user, locations=None):
    """Riapre tutti i giorni confermati della settimana (quelli in bozza
    restano come sono)."""
    count = 0
    found = DayConfirmation.objects.filter(
        company=company, date__gte=monday,
        date__lte=monday + timedelta(days=6),
    )
    if locations is not None:
        found = found.filter(location__in=list(locations))
    for confirmation in found.select_related("location"):
        if reopen(company, confirmation.location, confirmation.date, user,
                  note="riapertura settimana"):
            count += 1
    return count


def ensure_editable(company, location, day):
    """Un giorno confermato non si modifica: prima va riaperto."""
    if is_confirmed(company, location, day):
        raise PublishError(
            "Gli orari di questo giorno sono confermati: riaprili per "
            "modificarli."
        )
