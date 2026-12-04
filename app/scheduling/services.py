from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Q

from core.models import Location, Owner

from .models import Company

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


def _local_midnight(day, tz):
    return datetime.combine(day, time.min, tzinfo=tz)


def week_grid(company, monday):
    """Dati per il calendario: una riga per persona, una cella per giorno."""
    tz = company.tz
    start = _local_midnight(monday, tz)
    end = _local_midnight(monday + timedelta(days=7), tz)

    shifts = list(
        company.shifts.filter(start_at__gte=start, start_at__lt=end)
        .select_related("location")
        .order_by("start_at")
    )
    show_location = company.owner.locations.count() > 1

    cells = defaultdict(lambda: defaultdict(list))
    hours = defaultdict(Decimal)
    for shift in shifts:
        local_start = shift.start_at.astimezone(tz)
        local_end = shift.end_at.astimezone(tz)
        label = f"{local_start:%H:%M}–{local_end:%H:%M}"
        if local_end.date() != local_start.date():
            label += " (+1)"
        cells[shift.staff_id][local_start.date()].append({
            "id": shift.pk,
            "label": label,
            "job_title": shift.job_title,
            "location": shift.location.name if show_location else "",
            "hours": shift.net_hours,
        })
        hours[shift.staff_id] += shift.net_hours

    people = company.staff.filter(
        Q(is_active=True) | Q(pk__in=list(cells.keys()))
    )
    days = [monday + timedelta(days=i) for i in range(7)]
    rows = []
    for person in people:
        total = hours[person.pk]
        rows.append({
            "staff": person,
            "cells": [
                {"date": day, "shifts": cells[person.pk][day]} for day in days
            ],
            "hours": total,
            "contract": person.weekly_hours,
            "over": bool(
                person.weekly_hours is not None
                and total > person.weekly_hours
            ),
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
    con turni gia' presenti) vengono saltati. Restituisce (copiati, saltati).
    """
    tz = company.tz
    start = _local_midnight(source_monday, tz)
    end = _local_midnight(source_monday + timedelta(days=7), tz)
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
