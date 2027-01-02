from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from core.models import Location, Owner

from .models import (
    DAY_START_HOUR, Company, Contract, DayOff, ShiftToReassign, StaffMember,
    TimeOffRequest, WorkShift,
)

DAY_NAMES = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
DEFAULT_LOCATION_NAME = "Sede principale"
OFF_LABELS = {
    "vacation": "FERIE", "sick": "MALATTIA", "off": "OFF",
    "permission": "PERMESSO",
}
CREDIT_LABELS = {
    TimeOffRequest.VACATION: "ferie", TimeOffRequest.SICK: "malattia",
    TimeOffRequest.PERMISSION: "permesso",
}


def get_or_create_company(user):
    """Azienda dell'utente, creata al primo accesso con la sede di base.

    Restituisce None se l'utente non e' un titolare (Owner).
    """
    owner = Owner.objects.filter(user=user).first()
    if owner is None:
        return None

    # get_full_name() restituisce uno spazio se nome e cognome sono vuoti.
    name = user.display_name or "La mia azienda"
    company, _ = Company.objects.get_or_create(
        owner=owner, defaults={"name": name}
    )
    # Il nome nato dall'email (profilo ancora vuoto) segue il profilo quando
    # il titolare compila ragione sociale o nome e cognome.
    if company.name.strip() in ("", user.email) and name != user.email:
        company.name = name
        company.save(update_fields=["name"])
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
        if DayOff.objects.filter(
            staff=person, date=day, request__isnull=False
        ).exists():
            return (
                f"Il {day:%d/%m/%Y} di {person} e' un'assenza approvata: "
                "per toglierla annulla la richiesta dalle Richieste."
            )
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


def end_employment(company, person, end_date):
    """Chiude il rapporto: i turni dopo l'ultimo giorno di lavoro vengono
    tolti e segnati da riassegnare. Restituisce quanti sono."""
    after = day_bounds(end_date + timedelta(days=1), company.tz)[0]
    shifts = list(person.shifts.filter(start_at__gte=after))
    for shift in shifts:
        ShiftToReassign.objects.create(
            company=company, staff=person, location=shift.location,
            start_at=shift.start_at, end_at=shift.end_at,
            break_minutes=shift.break_minutes, job_title=shift.job_title,
            task=shift.task,
        )
        shift.delete()
    return len(shifts)


def close_ended_staff(company_or_none=None, today=None):
    """Chi ha superato l'ultimo giorno di lavoro non e' piu' attivo."""
    today = today or timezone.localdate()
    found = StaffMember.objects.filter(
        is_active=True, end_date__isnull=False, end_date__lt=today
    )
    if company_or_none is not None:
        found = found.filter(company=company_or_none)
    return found.update(is_active=False)


def contracts_between(company, first_day, last_day):
    """Contratti e variazioni che toccano il periodo: {id persona: [..]}."""
    found = {}
    touching = Contract.objects.filter(
        company=company, start_date__lte=last_day
    ).filter(Q(end_date__isnull=True) | Q(end_date__gte=first_day))
    for contract in touching:
        found.setdefault(contract.staff_id, []).append(contract)
    return found


def terms_for_day(contracts, day):
    """Condizioni valide nel giorno: (ore settimanali, riposo, variazione).

    La variazione, se c'e', sostituisce le ore del contratto; i giorni di
    riposo sono i suoi se li indica, altrimenti quelli del contratto. Senza
    contratto ne' variazione in vigore: (None, insieme vuoto, None).
    """
    base = variation = None
    for contract in contracts:
        if contract.covers(day):
            if contract.is_variation:
                variation = contract
            else:
                base = contract
    if base is None and variation is None:
        return None, set(), None
    if variation is None:
        return base.weekly_hours, base.rest_day_set, None
    rest = variation.rest_day_set or (base.rest_day_set if base else set())
    return variation.weekly_hours, rest, variation


def default_day_hours(contracts, day):
    """Ore di un giorno lavorativo (ore settimanali / giorni lavorativi).

    None se non c'e' un contratto, o se il giorno e' di riposo.
    """
    weekly, rest, _ = terms_for_day(contracts, day)
    if weekly is None or day.weekday() in rest:
        return None
    return Decimal(weekly) / max(1, 7 - len(rest))


def absence_credits(company, first_day, last_day, contracts=None):
    """Ore di assenza approvata da sommare a quelle lavorate.

    Malattia e ferie valgono le ore di un giorno lavorativo; un permesso
    le ore indicate, oppure (giorno intero) quelle contate all'approvazione.
    I giorni di riposo non contano. Restituisce
    {(id persona, giorno): (minuti, tipo)}.
    """
    if contracts is None:
        contracts = contracts_between(company, first_day, last_day)
    credits = {}
    requests = TimeOffRequest.objects.filter(
        company=company, status=TimeOffRequest.APPROVED,
        kind__in=tuple(CREDIT_LABELS),
        start_date__lte=last_day, end_date__gte=first_day,
    )
    for item in requests:
        person_contracts = contracts.get(item.staff_id, [])
        day = max(item.start_date, first_day)
        while day <= min(item.end_date, last_day):
            daily = default_day_hours(person_contracts, day)
            if daily is not None:
                if item.kind != TimeOffRequest.PERMISSION:
                    hours = daily
                elif item.hours:
                    hours = item.hours
                elif item.credit_hours is not None:
                    hours = item.credit_hours
                else:
                    hours = daily
                key = (item.staff_id, day)
                before = credits.get(key, (0, item.kind))[0]
                credits[key] = (
                    before + int(round(float(hours) * 60)), item.kind,
                )
            day += timedelta(days=1)
    return credits


def staff_contracts(company, staff, today):
    """Contratto e variazioni di ogni persona, per la lista dipendenti.

    Per ogni persona imposta: current_contract, next_contract (se non ce
    n'e' uno in corso), expires_in (giorni alla scadenza, se entro 30),
    current_variation e next_variation.
    """
    by_staff = {}
    for contract in Contract.objects.filter(company=company).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=today)
    ):
        by_staff.setdefault(contract.staff_id, []).append(contract)
    for person in staff:
        person.current_contract = person.next_contract = None
        person.current_variation = person.next_variation = None
        person.expires_in = None
        for contract in by_staff.get(person.pk, []):  # in ordine di data
            if contract.is_variation:
                if contract.covers(today):
                    person.current_variation = contract
                elif person.next_variation is None:
                    person.next_variation = contract
            elif contract.covers(today):
                person.current_contract = contract
            elif person.next_contract is None:
                person.next_contract = contract
        current = person.current_contract
        if current and current.end_date:
            days = (current.end_date - today).days
            if days <= 30:
                person.expires_in = days
    return staff


def has_contract_from(person, today):
    """True se ha un contratto in corso o che deve ancora iniziare."""
    return person.contracts.filter(kind=Contract.CONTRACT).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=today)
    ).exists()


def _hours(minutes):
    """Minuti in ore, con una cifra decimale (zero resta zero)."""
    return (Decimal(minutes) / 60).quantize(Decimal("0.1"))


def staff_in_locations(company, locations):
    """Persone abbinate ad almeno una delle sedi, o a nessuna (a tutte)."""
    return company.staff.filter(
        Q(locations=None) | Q(locations__in=list(locations))
    ).distinct()


def managers_for(company, person):
    """Preposti che seguono le sedi di `person` (tutti se non ha sedi)."""
    from . import plans

    if not plans.allows(company, "managers"):
        return []
    found = []
    place_ids = {place.pk for place in person.locations.all()}
    managers = StaffMember.objects.filter(
        company=company, is_active=True, user__isnull=False,
        manages__isnull=False,
    ).distinct().prefetch_related("manages")
    for manager in managers:
        if manager.pk == person.pk or not manager.user.has_usable_password():
            continue
        mine = {place.pk for place in manager.manages.all()}
        if not place_ids or place_ids & mine:
            found.append(manager)
    return found


def week_grid(company, monday, confirmed_only=False, locations=None,
              always=None):
    """Dati per il calendario: una riga per persona, una cella per giorno.

    Con `confirmed_only` (vista dei dipendenti) ci sono solo i turni dei
    giorni confermati. Per il titolare ogni giorno dice se e' in bozza.
    Con `locations` si vedono solo i turni di quelle sedi e le persone
    abbinate; gli straordinari restano quelli di tutta la settimana, in
    qualunque sede abbia lavorato la persona.
    La persona `always` ha sempre la sua riga, anche senza contratto: serve
    alla pagina del dipendente.
    """
    from . import publishing

    tz = company.tz
    start = day_bounds(monday, tz)[0]
    end = day_bounds(monday + timedelta(days=7), tz)[0]

    base = list(
        company.shifts.filter(start_at__gte=start, start_at__lt=end)
        .select_related("location", "task")
        .order_by("start_at")
    )
    confirmed = publishing.confirmed_set(
        company, monday, monday + timedelta(days=6)
    )
    if confirmed_only:
        base = publishing.visible(company, base, confirmed)
    place_ids = (
        None if locations is None else {place.pk for place in locations}
    )
    shifts = [
        shift for shift in base
        if place_ids is None or shift.location_id in place_ids
    ]
    drafts = {
        business_day(shift.start_at, tz) for shift in shifts
        if (shift.location_id, business_day(shift.start_at, tz))
        not in confirmed
    }
    show_location = company.owner.locations.count() > 1
    off = days_off(company, monday, monday + timedelta(days=6))
    off_kinds = {
        (staff_id, day): kind for staff_id, day, kind in
        DayOff.objects.filter(
            company=company, request__isnull=False,
            date__gte=monday, date__lte=monday + timedelta(days=6),
        ).values_list("staff_id", "date", "request__kind")
    }
    contracts = contracts_between(
        company, monday, monday + timedelta(days=6)
    )
    credits = absence_credits(
        company, monday, monday + timedelta(days=6), contracts
    )

    cells = defaultdict(lambda: defaultdict(list))
    hours = defaultdict(Decimal)
    hours_all = defaultdict(Decimal)
    minutes = defaultdict(int)
    for shift in base:
        hours_all[shift.staff_id] += shift.net_hours
        minutes[(shift.staff_id, business_day(shift.start_at, tz))] += (
            shift.net_minutes
        )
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
            "task": shift.task.name if shift.task_id else "",
            "task_color": shift.task.color if shift.task_id else "",
            "location": shift.location.name if show_location else "",
            "hours": shift.net_hours,
        })
        hours[shift.staff_id] += shift.net_hours

    # Chi non ha nessun contratto in questa settimana non si mostra, a meno
    # che abbia dei turni (ad esempio a fine contratto).
    everyone = list(company.staff.filter(
        Q(is_active=True) | Q(pk__in=list(cells.keys()))
    ).prefetch_related("locations"))
    if place_ids is not None:
        everyone = [
            person for person in everyone
            if person.pk in cells or person.works_at_any(place_ids)
        ]
    # Chi ha finito il rapporto prima di questa settimana non compare,
    # a meno che abbia turni: lo storico resta in quelle settimane.
    everyone = [
        person for person in everyone
        if person.pk in cells
        or person.end_date is None or person.end_date >= monday
    ]
    people = [
        person for person in everyone
        if person.pk in cells or contracts.get(person.pk)
    ]
    if always is not None and always not in people:
        people.append(always)
    hidden = [
        person for person in everyone
        if person.is_active and person not in people
    ]
    days = [monday + timedelta(days=i) for i in range(7)]
    rows = []
    for person in people:
        total = hours[person.pk]
        person_contracts = contracts.get(person.pk, [])
        grid_cells = []
        contract_minutes = 0.0
        counted_minutes = 0
        credit_minutes = 0
        rest_minutes = 0
        has_contract = False
        uncovered = False
        for day in days:
            worked = minutes[(person.pk, day)]
            weekly, rest, _ = terms_for_day(person_contracts, day)
            is_rest = False
            credit, credit_kind = credits.get((person.pk, day), (0, None))
            ended = not person.employed_on(day)
            if ended:
                weekly = None
                credit = 0
            if weekly is None:
                # Senza contratto quel giorno: nessun conteggio, solo avviso.
                uncovered = uncovered or (worked > 0 and not ended)
            else:
                has_contract = True
                contract_minutes += float(weekly) * 60 / 7
                is_rest = day.weekday() in rest
                if is_rest:
                    rest_minutes += worked
                else:
                    counted_minutes += worked
                    credit_minutes += credit
            grid_cells.append({
                "date": day,
                "shifts": cells[person.pk][day],
                "off": (person.pk, day) in off,
                "off_locked": (person.pk, day) in off_kinds,
                "off_label": OFF_LABELS.get(
                    off_kinds.get((person.pk, day)), "OFF"
                ),
                "credit": _hours(credit) if credit else None,
                "credit_label": CREDIT_LABELS.get(credit_kind, ""),
                "rest": is_rest,
                "rest_worked": _hours(worked if is_rest else 0),
                "no_contract": weekly is None and worked > 0 and not ended,
                "ended": ended,
            })
        # Straordinario: il totale della settimana (ore lavorate piu' ore di
        # assenza) oltre le ore di contratto (un giorno lungo e uno corto si
        # compensano) e, per intero, quello lavorato nei giorni di riposo.
        overtime = rest_minutes + max(
            0, counted_minutes + credit_minutes - round(contract_minutes)
        )
        variation = next((c for c in person_contracts if c.is_variation), None)
        rows.append({
            "staff": person,
            "cells": grid_cells,
            "hours": total,
            "hours_all": hours_all[person.pk],
            "absence": _hours(credit_minutes),
            "contract": (
                _hours(round(contract_minutes)) if has_contract else None
            ),
            "overtime": _hours(overtime),
            "change": variation,
            "over": overtime > 0,
            "no_contract": uncovered,
        })

    return {
        "days": [
            {"date": day, "name": DAY_NAMES[i], "draft": day in drafts}
            for i, day in enumerate(days)
        ],
        "has_drafts": bool(drafts),
        "has_confirmed": bool(confirmed),
        "rows": rows,
        "hidden": hidden,
        "total_hours": sum(hours.values(), Decimal(0)),
    }


def _shift_by_week(moment, tz):
    """Stesso orario di parete, una settimana dopo (regge il cambio ora)."""
    local = moment.astimezone(tz).replace(tzinfo=None) + timedelta(days=7)
    return local.replace(tzinfo=tz)


def copy_week(company, source_monday, locations=None):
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
    ).select_related("staff", "location", "task")
    if locations is not None:
        source = source.filter(location__in=list(locations))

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
            task=shift.task,
            note=shift.note,
        )
        try:
            clone.save()
        except ValidationError:
            skipped += 1
        else:
            copied += 1
    return copied, skipped


def dashboard(company, monday, now):
    """Numeri riassuntivi della settimana per la dashboard del titolare."""
    tz = company.tz
    today = business_day(now, tz)
    grid = week_grid(company, monday)
    rows = grid["rows"]

    staff = list(company.staff.filter(is_active=True))
    staff_contracts(company, staff, today)

    start = day_bounds(monday, tz)[0]
    end = day_bounds(monday + timedelta(days=7), tz)[0]
    week_shifts = list(
        company.shifts.filter(start_at__gte=start, start_at__lt=end)
    )

    places = {}
    for location in company.owner.locations.order_by("name"):
        places[location.pk] = {
            "location": location, "shifts": 0, "hours": Decimal(0),
            "people": set(),
        }
    for shift in week_shifts:
        place = places.get(shift.location_id)
        if place is None:
            continue
        place["shifts"] += 1
        place["hours"] += shift.net_hours
        place["people"].add(shift.staff_id)
    locations = []
    for place in places.values():
        place["people"] = len(place["people"])
        locations.append(place)

    today_start, today_end = day_bounds(today, tz)
    working_today = {
        shift.staff_id for shift in week_shifts
        if today_start <= shift.start_at < today_end
    }
    in_week = monday <= today <= monday + timedelta(days=6)

    overtime_rows = sorted(
        (row for row in rows if row["over"]),
        key=lambda row: row["overtime"], reverse=True,
    )
    return {
        "locations": locations,
        "location_count": len(locations),
        "staff_count": len(staff),
        "total_hours": grid["total_hours"],
        "contract_hours": sum(
            (row["contract"] for row in rows if row["contract"]), Decimal(0)
        ),
        "overtime_hours": sum(
            (row["overtime"] for row in rows), Decimal(0)
        ),
        "shift_count": len(week_shifts),
        "scheduled_people": len({s.staff_id for s in week_shifts}),
        "days_off": len(days_off(
            company, monday, monday + timedelta(days=6)
        )),
        "overtime_rows": overtime_rows,
        "no_contract": [p for p in staff if p.current_contract is None
                        and p.current_variation is None],
        "expiring": sorted(
            (p for p in staff if p.expires_in is not None),
            key=lambda p: p.expires_in,
        ),
        "uncovered": [r["staff"] for r in rows if r["no_contract"]],
        "unscheduled": (
            [p for p in staff if p.pk not in {
                s.staff_id for s in week_shifts}]
        ),
        "working_today": len(working_today) if in_week else None,
        "today": today,
        "to_reassign": list(
            company.shifts_to_reassign.filter(resolved_at__isnull=True)
            .select_related("staff", "location")
        ),
        "pending_requests": company.time_off_requests.filter(
            status="pending").count(),
    }
