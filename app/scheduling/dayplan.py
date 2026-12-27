"""Pianificazione di un giorno: dati per la timeline e salvataggio.

La timeline lavora in ore dalla mezzanotte del giorno scelto (un turno che
finisce alle 02:00 del giorno dopo va da 22 a 26) e in multipli di 15 minuti.
Il salvataggio sostituisce, in un'unica transazione, i turni del giorno per
la sede scelta: se una sola riga non e' valida non viene salvato niente.
"""
import math
from datetime import datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from . import daytemplates, services
from .models import DayHours, WorkShift

MAX_SHIFTS_PER_DAY = 6
WINDOW_HOURS = 24


class PlanError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


def _wall_hours(moment, day, tz):
    """Ore dalla mezzanotte di `day`, secondo l'orologio locale."""
    local = moment.astimezone(tz).replace(tzinfo=None)
    return (local - datetime.combine(day, time.min)).total_seconds() / 3600


def _at(day, hours, tz):
    naive = datetime.combine(day, time.min) + timedelta(hours=hours)
    return naive.replace(tzinfo=tz)


def _round_quarter(hours):
    return round(hours * 4) / 4


def _quarter(value):
    """Ore in multipli di 15 minuti, oppure None se il valore non e' valido."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    if abs(value * 4 - round(value * 4)) > 1e-6:
        return None
    return _round_quarter(value)


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def day_data(company, day, location):
    """Dati della timeline: persone attive e turni del giorno nella sede."""
    tz = company.tz
    start, end = services.day_bounds(day, tz)
    shifts = WorkShift.objects.filter(
        company=company,
        location=location,
        start_at__gte=start,
        start_at__lt=end,
    ).order_by("start_at")

    off = services.staff_off_on(company, day)
    window_end = services.DAY_START_HOUR + WINDOW_HOURS
    spans = []
    by_staff = {}
    for shift in shifts:
        first = _wall_hours(shift.start_at, day, tz)
        last = _wall_hours(shift.end_at, day, tz)
        by_staff.setdefault(shift.staff_id, []).append({
            "id": shift.pk,
            "start": first,
            "duration": last - first,
            "break_minutes": shift.break_minutes,
            "job_title": shift.job_title,
            "task": shift.task_id,
            # Un turno che continua oltre il giorno non si modifica qui.
            "locked": last > window_end + 1e-6,
        })
        spans.append((first, min(last, window_end)))

    # Si propone solo chi ha un contratto (o una variazione) valido nel
    # giorno; chi ha gia' dei turni resta, ma viene segnalato.
    contracts = services.contracts_between(company, day, day)
    # Con piu' sedi si propone chi e' abbinato a questa (o a nessuna).
    people = [
        person for person in company.staff.filter(is_active=True)
        .prefetch_related("locations")
        if person.pk not in off and person.employed_on(day)
        and (person.works_at(location) or person.pk in by_staff)
    ]
    # Chi ha gia' un turno in un'altra sede nello stesso giorno.
    elsewhere = {}
    for other in WorkShift.objects.filter(
        company=company, start_at__gte=start, start_at__lt=end
    ).exclude(location=location).select_related("location"):
        elsewhere.setdefault(other.staff_id, other.location.name)
    # Chi ha lasciato l'azienda resta nello storico dei giorni in cui
    # lavorava (con i suoi turni), ma non e' piu' disponibile.
    listed = {person.pk for person in people}
    former = [
        person for person in company.staff.filter(pk__in=list(by_staff))
        if person.pk not in listed and person.pk not in off
        and person.end_date is not None and person.employed_on(day)
    ]
    # Giorno di riposo da contratto: si puo' comunque pianificare (le ore
    # contano come straordinari), ma la riga lo segnala.
    resting = {
        person.pk for person in people
        if day.weekday()
        in services.terms_for_day(contracts.get(person.pk, []), day)[1]
    }
    covered = {
        person.pk for person in people
        if services.terms_for_day(contracts.get(person.pk, []), day)[0]
        is not None
    }
    employees = [
        person for person in people
        if person.pk in covered or person.pk in by_staff
    ] + former

    # Righe per orario di inizio del primo turno (a parita' la fine, poi il
    # nome); chi non ha turni va in fondo, per nome.
    def order(person):
        mine = by_staff.get(person.pk)
        if not mine:
            return (1, 0, 0, person.full_name.lower())
        first = min(
            mine, key=lambda x: (x["start"], x["start"] + x["duration"]))
        return (0, first["start"], first["start"] + first["duration"],
                person.full_name.lower())

    employees.sort(key=order)

    window = day_window(company, day, location, spans)

    return {
        "date": day.isoformat(),
        "location": location.pk,
        "startHour": window["open"],
        "hours": window["close"] - window["open"],
        "window": window,
        "employees": [
            {
                "id": person.pk,
                "name": person.full_name + (
                    " (riposo)" if person.pk in resting else ""
                ) + (
                    f" (gia' a {elsewhere[person.pk]})"
                    if person.pk in elsewhere else ""
                ),
                "rest_day": person.pk in resting,
                "job_title": person.job_title,
                "shifts": by_staff.get(person.pk, []),
                "no_contract": person.pk not in covered
                and person not in former,
                "former": person in former,
            }
            for person in employees
        ],
        # Chi e' in off non viene caricato nella timeline.
        "off": [
            person.full_name
            for person in company.staff.filter(is_active=True, pk__in=off)
        ],
        # Senza contratto valido nel giorno e senza turni: non disponibili.
        "no_contract": [
            person.full_name for person in people
            if person.pk not in covered and person.pk not in by_staff
        ],
        # Hanno dei turni ma nessun contratto valido nel giorno.
        "uncovered": [
            person.full_name for person in people
            if person.pk not in covered and person.pk in by_staff
        ],
        "templates": daytemplates.template_list(company),
        "tasks": [
            {"id": task.pk, "name": task.name, "color": task.color}
            for task in location.tasks.filter(is_active=True)
        ],
    }


def _hour_label(hour):
    text = f"{hour % 24:02d}:00"
    return text + " del giorno dopo" if hour > 24 else text


def day_window(company, day, location, spans=()):
    """Finestra mostrata nella timeline: (apertura, chiusura) in ore.

    Quella scelta per il giorno, oppure le 24 ore dalle 06 alle 06. Se ci
    sono turni fuori orario la finestra si allarga per mostrarli tutti.
    """
    first = services.DAY_START_HOUR
    last = first + WINDOW_HOURS
    saved = DayHours.objects.filter(
        company=company, location=location, date=day
    ).first()
    open_, close = (
        (saved.open_hour, saved.close_hour) if saved else (first, last)
    )
    chosen = (open_, close)
    for start, end in spans:
        open_ = min(open_, max(math.floor(start + 1e-6), first))
        close = max(close, min(math.ceil(end - 1e-6), last))
    return {
        "open": open_,
        "close": close,
        "close_clock": _hour_label(close),
        "default": not saved,
        "expanded": bool(saved) and (open_, close) != chosen,
        "choice": chosen,
    }


def set_day_hours(company, day, location, open_hour, close_hour):
    """Imposta l'orario del giorno. Solleva ValidationError se non valido."""
    entry = DayHours(
        company=company, location=location, date=day,
        open_hour=open_hour, close_hour=close_hour,
    )
    entry.clean()
    DayHours.objects.update_or_create(
        location=location, date=day,
        defaults={
            "company": company, "open_hour": open_hour,
            "close_hour": close_hour,
        },
    )


def reset_day_hours(company, day, location):
    DayHours.objects.filter(
        company=company, location=location, date=day
    ).delete()


def _clock(hours):
    """Ore dalla mezzanotte -> "HH:MM" (oltre le 24 e' il giorno dopo)."""
    total = round(hours * 60)
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def print_data(company, day, location):
    """Dati per la stampa del giorno: chi lavora, quando, e le barre."""
    data = day_data(company, day, location)
    first = data["startHour"]
    length = data["hours"]
    tasks = {
        task.pk: {"name": task.name, "color": task.color}
        for task in location.tasks.all()
    }
    rows = []
    total = 0.0
    for person in data["employees"]:
        if not person["shifts"]:
            continue
        shifts = []
        worked = 0.0
        for shift in sorted(person["shifts"], key=lambda s: s["start"]):
            net = shift["duration"] - shift["break_minutes"] / 60
            worked += net
            left = (shift["start"] - first) / length * 100
            width = shift["duration"] / length * 100
            shifts.append({
                "label": (
                    f"{_clock(shift['start'])}–"
                    f"{_clock(shift['start'] + shift['duration'])}"
                ),
                "next_day": shift["start"] + shift["duration"] > 24,
                "break_minutes": shift["break_minutes"],
                "job_title": shift["job_title"],
                "task": tasks.get(shift["task"], {}).get("name", ""),
                "color": tasks.get(shift["task"], {}).get("color", ""),
                "left": round(max(left, 0), 2),
                "width": round(min(width, 100 - max(left, 0)), 2),
            })
        total += worked
        rows.append({
            "name": person["name"],
            "job_title": person["job_title"],
            "shifts": shifts,
            "hours": round(worked, 2),
            "start": min(s["start"] for s in person["shifts"]),
        })
    rows.sort(key=lambda r: (r["start"], r["name"]))
    return {
        "rows": rows,
        "total_hours": round(total, 2),
        "off": data["off"],
        "hours_scale": [
            {
                "label": f"{(first + i) % 24:02d}",
                "left": round(i / length * 100, 3),
            }
            for i in range(length)
        ],
        "hours": length,
        "window": data["window"],
    }


def _task_id(item, valid):
    """Mansione scelta per il blocco: None = nessuna, False = non valida."""
    value = item.get("task")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return value if value in valid else False


def _details(item):
    """Mansione e pausa di un turno nuovo, oppure None se non validi."""
    title = item.get("job_title", "")
    pause = item.get("break_minutes", 0)
    if not isinstance(title, str) or len(title.strip()) > 100:
        return None
    if isinstance(pause, bool) or not isinstance(pause, int):
        return None
    if not 0 <= pause <= 600:
        return None
    return {"job_title": title.strip(), "break_minutes": pause}


def _parse(company, day, location, payload):
    """Controlla il contenuto ricevuto.

    Restituisce [(persona, [(id, inizio, fine, dettagli)], id eliminati)].
    Un turno con inizio None e' "bloccato": va lasciato com'e'. I dettagli
    (mansione, pausa) servono solo ai turni nuovi, ad esempio quelli che
    arrivano da un template.
    """
    first = services.DAY_START_HOUR
    last = first + WINDOW_HOURS
    people = {
        p.pk: p for p in company.staff.filter(
            Q(is_active=True) | Q(end_date__gte=day)
        )
    }
    valid_tasks = set(location.tasks.values_list("pk", flat=True))
    off = services.staff_off_on(company, day)

    rows = payload.get("employees")
    if not isinstance(rows, list):
        raise PlanError(["Dati non validi."])

    errors, plan, seen = [], [], set()
    for row in rows:
        person_id = row.get("id") if isinstance(row, dict) else None
        person = people.get(person_id) if _is_id(person_id) else None
        if person is None or person.pk in seen:
            errors.append("Dipendente non valido.")
            continue
        seen.add(person.pk)
        if not person.employed_on(day):
            errors.append(
                f"{person} ha concluso il rapporto il "
                f"{person.end_date:%d/%m/%Y}."
            )
            continue
        if person.pk in off:
            errors.append(
                f"{person} e' in off in questo giorno: ricarica la pagina."
            )
            continue

        items = row.get("shifts")
        if not isinstance(items, list):
            errors.append(f"{person}: dati non validi.")
            continue
        if len(items) > MAX_SHIFTS_PER_DAY:
            errors.append(
                f"{person}: al massimo {MAX_SHIFTS_PER_DAY} turni al giorno."
            )
            continue

        deleted = row.get("deleted", [])
        if not isinstance(deleted, list) or not all(map(_is_id, deleted)):
            errors.append(f"{person}: dati non validi.")
            continue

        parsed = []
        for item in items:
            if not isinstance(item, dict):
                errors.append(f"{person}: dati non validi.")
                continue
            shift_id = item.get("id")
            if item.get("locked") is True:
                # Turno che non si modifica qui: resta com'e'.
                if _is_id(shift_id):
                    parsed.append((shift_id, None, None, {}))
                else:
                    errors.append(f"{person}: dati non validi.")
                continue
            start = _quarter(item.get("start"))
            end = _quarter(item.get("end"))
            valid = (
                (shift_id is None or _is_id(shift_id))
                and start is not None
                and end is not None
                and first <= start < last
                and start < end <= last
            )
            if not valid:
                errors.append(f"{person}: orario non valido.")
                continue
            details = _details(item) if shift_id is None else {}
            if details is None:
                errors.append(f"{person}: dati non validi.")
                continue
            if "task" in item:
                task = _task_id(item, valid_tasks)
                if task is False:
                    errors.append(f"{person}: mansione non valida.")
                    continue
                details["task"] = task
            parsed.append((shift_id, start, end, details))

        ids = [i for i, _, _, _ in parsed if i is not None]
        if len(ids) != len(set(ids)) or set(ids) & set(deleted):
            errors.append(f"{person}: turni duplicati.")
        plan.append((person, parsed, set(deleted)))

    if errors:
        raise PlanError(errors)
    return plan


def save_day(company, day, location, payload):
    """Sostituisce i turni del giorno nella sede con quelli ricevuti.

    I dettagli dei turni gia' esistenti (pausa, mansione, note) restano.
    Restituisce i dati aggiornati, oppure solleva PlanError senza salvare.
    """
    tz = company.tz
    win_start, win_end = services.day_bounds(day, tz)
    plan = _parse(company, day, location, payload)

    errors = []
    with transaction.atomic():
        for person, parsed, deleted in plan:
            existing = {
                shift.pk: shift
                for shift in WorkShift.objects.select_for_update().filter(
                    company=company, location=location, staff=person,
                    start_at__gte=win_start, start_at__lt=win_end,
                )
            }
            kept = {i for i, _, _, _ in parsed if i is not None}
            locked = {i for i, start, _, _ in parsed if start is None}

            # Se qualcuno ha cambiato i turni nel frattempo, non si
            # sovrascrive: chi salva deve prima ricaricare la pagina.
            if kept - set(existing) or set(existing) - kept - deleted:
                errors.append(
                    f"{person}: i turni sono cambiati, ricarica la pagina."
                )
                continue

            # Prima si tolgono i vecchi turni, poi si ricreano: cosi' uno
            # spostamento non entra in conflitto con la posizione di prima.
            WorkShift.objects.filter(
                pk__in=[pk for pk in existing if pk not in locked]
            ).delete()

            for shift_id, start, end, details in parsed:
                if start is None:
                    continue
                old = existing.get(shift_id)
                start_at, end_at = _at(day, start, tz), _at(day, end, tz)
                if old is not None:
                    # Un orario non toccato resta preciso al minuto.
                    old_start = _wall_hours(old.start_at, day, tz)
                    old_end = _wall_hours(old.end_at, day, tz)
                    if _round_quarter(old_start) == start:
                        start_at = old.start_at
                    if _round_quarter(old_end) == end:
                        end_at = old.end_at

                minutes = (end_at - start_at).total_seconds() / 60
                pause = (
                    old.break_minutes if old
                    else details.get("break_minutes", 0)
                )
                if pause >= minutes:
                    pause = 0

                shift = WorkShift(
                    pk=shift_id if old else None,
                    company=company,
                    location=location,
                    staff=person,
                    start_at=start_at,
                    end_at=end_at,
                    break_minutes=pause,
                    job_title=(
                        old.job_title if old else details.get("job_title", "")
                    ),
                    task_id=(
                        details["task"] if "task" in details
                        else (old.task_id if old else None)
                    ),
                    note=old.note if old else "",
                )
                try:
                    shift.save()
                except ValidationError as error:
                    errors.extend(f"{person}: {m}" for m in error.messages)

        if errors:
            # L'eccezione annulla tutta la transazione.
            raise PlanError(errors)

    return day_data(company, day, location)
