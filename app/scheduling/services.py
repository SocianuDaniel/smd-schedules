from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Q

from core.models import Location, Owner

from .models import (
    DAY_START_HOUR, Company, ContractChange, DayOff, WorkShift,
)

DAY_NAMES = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
DEFAULT_LOCATION_NAME = "Sede principale"


def get_or_create_company(user):
    """Azienda dell'utente, creata al primo accesso con la sede di base.

    Restituisce None se l'utente non e' un titolare (Owner).
    """
    owner = Owner.objects.filter(user=user).first()
    if owner is None:
        return None

    # get_full_name() restituisce uno spazio se nome e cognome sono vuoti.
    name = (
        user.company_name.strip()
        or user.get_full_name().strip()
        or user.email
        or "La mia azienda"
    )
    company, _ = Company.objects.get_or_create(
        owner=owner, defaults={"name": name}
    )
    ensure_default_location(company)
    return company


def ensure_default_location(company):
    """Ogni azienda ha almeno una sede, anche se nel piano gratuito
    non viene mostrata."""
    if not company.owner.locations.exists():
        Location.objects.create(
            owner=company.owner,
            name=DEFAULT_LOCATION_NAME,
            show_in_search_home=False,
        )


def monday_of(day):
    return day - timedelta(days=day.weekday())


def parse_week(value, today=None):
    """Lunedi' della settimana indicata (AAAA-MM-GG), altrimenti di oggi."""
    today = today or date.today()
    try:
        day = date.fromisoformat(value) if value else today
    except ValueError:
        day = today
    return monday_of(day)


def day_bounds(day, tz):
    """Inizio e fine (escluso) del giorno di lavoro `day`."""
    start = datetime.combine(day, time(DAY_START_HOUR), tzinfo=tz)
    end = datetime.combine(
        day + timedelta(days=1), time(DAY_START_HOUR), tzinfo=tz
    )
    return start, end


def business_day(moment, tz):
    """Giorno di lavoro a cui appartiene un istante."""
    local = moment.astimezone(tz)
    return (local - timedelta(hours=DAY_START_HOUR)).date()


def parse_day(value, company):
    """Giorno di lavoro indicato (AAAA-MM-GG), altrimenti quello attuale."""
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return business_day(datetime.now(company.tz), company.tz)


def days_off(company, first_day, last_day):
    """Insieme di (id persona, giorno) in off tra due giorni (inclusi)."""
    return set(
        DayOff.objects.filter(
            company=company, date__gte=first_day, date__lte=last_day
        ).values_list("staff_id", "date")
    )


def staff_off_on(company, day):
    """Id delle persone in off nel giorno di lavoro `day`."""
    return set(
        DayOff.objects.filter(company=company, date=day).values_list(
            "staff_id", flat=True
        )
    )


def set_day_off(company, person, day, off):
    """Mette o toglie l'off. Restituisce un messaggio d'errore o None."""
    if not off:
        DayOff.objects.filter(staff=person, date=day).delete()
        return None
    if not person.is_active:
        return f"{person} non e' attivo."
    start, end = day_bounds(day, company.tz)
    if WorkShift.objects.filter(
        staff=person, start_at__gte=start, start_at__lt=end
    ).exists():
        return (
            f"{person} ha gia' dei turni il {day:%d/%m/%Y}: "
            "eliminali prima di mettere l'off."
        )
    DayOff.objects.get_or_create(
        company=company, staff=person, date=day
    )
    return None


def changes_between(company, first_day, last_day):
    """Variazioni che toccano il periodo: {id persona: [variazioni]}."""
    found = {}
    for change in ContractChange.objects.filter(
        company=company, start_date__lte=last_day, end_date__gte=first_day
    ):
        found.setdefault(change.staff_id, []).append(change)
    return found


def contract_for_day(person, day, changes):
    """Ore settimanali di contratto valide nel giorno `day` (o None)."""
    for change in changes:
        if change.start_date <= day <= change.end_date:
            return change.weekly_hours
    return person.weekly_hours


def day_overtime(person, day, changes, worked_minutes):
    """(quota di contratto del giorno, minuti di straordinario).

    La soglia del giorno e' quella del contratto in vigore quel giorno:
    le ore settimanali divise per i giorni lavorativi. In un giorno di
    riposo la soglia e' zero, quindi tutto cio' che si lavora e'
    straordinario. Un giorno sotto la soglia non compensa gli altri.
    Senza ore di contratto non ci sono straordinari.

    La quota serve a mostrare le ore di contratto della settimana: la
    soglia nei giorni lavorativi e zero nei giorni di riposo; se non ci
    sono giorni di riposo indicati, un settimo delle ore settimanali.
    """
    weekly = contract_for_day(person, day, changes)
    if weekly is None:
        return None, 0
    if day.weekday() in person.rest_day_set:
        return 0, worked_minutes
    threshold = person.daily_minutes(weekly)
    if person.rest_day_set:
        share = threshold
    else:
        share = round(float(weekly) * 60 / 7)
    return share, max(0, worked_minutes - threshold)


def staff_changes(company, staff, today):
    """Per ogni persona: (persona, variazione in corso, prossima)."""
    by_staff = {}
    for change in ContractChange.objects.filter(
        company=company, end_date__gte=today
    ):
        by_staff.setdefault(change.staff_id, []).append(change)
    result = []
    for person in staff:
        current = upcoming = None
        for change in by_staff.get(person.pk, []):  # in ordine di data
            if change.start_date <= today:
                current = change
            elif upcoming is None:
                upcoming = change
        result.append((person, current, upcoming))
    return result


def _hours(minutes):
    """Minuti in ore, con una cifra decimale (zero resta zero)."""
    return (Decimal(minutes) / 60).quantize(Decimal("0.1"))


def week_grid(company, monday):
    """Dati per il calendario: una riga per persona, una cella per giorno."""
    tz = company.tz
    start = day_bounds(monday, tz)[0]
    end = day_bounds(monday + timedelta(days=7), tz)[0]

    shifts = list(
        company.shifts.filter(start_at__gte=start, start_at__lt=end)
        .select_related("location")
        .order_by("start_at")
    )
    show_location = company.owner.locations.count() > 1
    off = days_off(company, monday, monday + timedelta(days=6))
    changes = changes_between(company, monday, monday + timedelta(days=6))

    cells = defaultdict(lambda: defaultdict(list))
    hours = defaultdict(Decimal)
    minutes = defaultdict(int)
    for shift in shifts:
        local_start = shift.start_at.astimezone(tz)
        local_end = shift.end_at.astimezone(tz)
        label = f"{local_start:%H:%M}–{local_end:%H:%M}"
        if local_end.date() != local_start.date():
            label += " (+1)"
        cells[shift.staff_id][business_day(shift.start_at, tz)].append({
            "id": shift.pk,
            "label": label,
            "job_title": shift.job_title,
            "location": shift.location.name if show_location else "",
            "hours": shift.net_hours,
        })
        hours[shift.staff_id] += shift.net_hours
        minutes[(shift.staff_id, business_day(shift.start_at, tz))] += (
            shift.net_minutes
        )

    people = company.staff.filter(
        Q(is_active=True) | Q(pk__in=list(cells.keys()))
    )
    days = [monday + timedelta(days=i) for i in range(7)]
    rows = []
    for person in people:
        total = hours[person.pk]
        person_changes = changes.get(person.pk, [])
        grid_cells = []
        contract_minutes = 0
        overtime_minutes = 0
        has_contract = False
        for day in days:
            contract, extra = day_overtime(
                person, day, person_changes, minutes[(person.pk, day)]
            )
            if contract is not None:
                has_contract = True
                contract_minutes += contract
            overtime_minutes += extra
            grid_cells.append({
                "date": day,
                "shifts": cells[person.pk][day],
                "off": (person.pk, day) in off,
                "overtime": _hours(extra),
            })
        rows.append({
            "staff": person,
            "cells": grid_cells,
            "hours": total,
            "contract": _hours(contract_minutes) if has_contract else None,
            "overtime": _hours(overtime_minutes),
            # Prima variazione che tocca la settimana (per l'asterisco).
            "change": person_changes[0] if person_changes else None,
            "over": overtime_minutes > 0,
        })

    return {
        "days": [
            {"date": day, "name": DAY_NAMES[i]} for i, day in enumerate(days)
        ],
        "rows": rows,
        "total_hours": sum(hours.values(), Decimal(0)),
    }


def _shift_by_week(moment, tz):
    """Stesso orario di parete, una settimana dopo (regge il cambio ora)."""
    local = moment.astimezone(tz).replace(tzinfo=None) + timedelta(days=7)
    return local.replace(tzinfo=tz)


def copy_week(company, source_monday):
    """Copia i turni della settimana su quella successiva.

    I turni che non si possono creare (persona non piu' attiva, conflitti
    con turni gia' presenti, giorni di off) vengono saltati.
    Restituisce (copiati, saltati).
    """
    tz = company.tz
    start = day_bounds(source_monday, tz)[0]
    end = day_bounds(source_monday + timedelta(days=7), tz)[0]
    source = company.shifts.filter(
        start_at__gte=start, start_at__lt=end, staff__is_active=True
    ).select_related("staff", "location")

    copied = skipped = 0
    for shift in source:
        clone = shift.__class__(
            company=company,
            location=shift.location,
            staff=shift.staff,
            start_at=_shift_by_week(shift.start_at, tz),
            end_at=_shift_by_week(shift.end_at, tz),
            break_minutes=shift.break_minutes,
            job_title=shift.job_title,
            note=shift.note,
        )
        try:
            clone.save()
        except ValidationError:
            skipped += 1
        else:
            copied += 1
    return copied, skipped
