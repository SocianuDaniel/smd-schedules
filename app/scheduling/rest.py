"""Riposi tra un turno e l'altro.

Regole (avvisi, non blocchi: la legge ha deroghe per contratto). Le soglie
sono nelle impostazioni dell'azienda (di solito 11 e 35 ore):
- giorni di lavoro consecutivi: riposo minimo tra la fine dell'ultimo turno
  di un giorno e l'inizio del primo del giorno dopo;
- un solo giorno di riposo in mezzo: riposo minimo piu' lungo;
- due o piu' giorni di riposo in mezzo: nessun problema.
I turni dello stesso giorno di lavoro (06:00-06:00), per esempio pranzo e
cena, non contano: e' lo stesso giorno.
"""
from datetime import datetime, time, timedelta

from .models import WorkShift
from .services import business_day


def _required(company, day_gap):
    if day_gap == 1:
        return company.rest_daily_hours
    if day_gap == 2:
        return company.rest_weekly_hours
    return 0


def violations(company, first_day, last_day, staff=None):
    """Riposi troppo brevi con almeno un giorno tra `first_day` e `last_day`.

    Ritorna una lista di dizionari ordinata per persona e data. `staff` e'
    un queryset o una lista per limitare il controllo.
    """
    if not company.rest_check:
        return []
    tz = company.tz
    start = datetime.combine(first_day - timedelta(days=3), time(0), tz)
    end = datetime.combine(last_day + timedelta(days=4), time(0), tz)
    shifts = WorkShift.objects.filter(
        company=company, start_at__lt=end, end_at__gt=start,
    ).select_related("staff").order_by("staff_id", "start_at")
    if staff is not None:
        shifts = shifts.filter(staff__in=staff)

    # per persona e giorno di lavoro: primo inizio e ultima fine
    days = {}
    for shift in shifts:
        day = business_day(shift.start_at, tz)
        entry = days.setdefault(shift.staff_id, {}).setdefault(
            day, [shift.start_at, shift.end_at, shift.staff])
        entry[0] = min(entry[0], shift.start_at)
        entry[1] = max(entry[1], shift.end_at)

    found = []
    for person_days in days.values():
        ordered = sorted(person_days)
        for before, after in zip(ordered, ordered[1:]):
            need = _required(company, (after - before).days)
            if not need:
                continue
            if after < first_day or before > last_day:
                continue
            gap = (
                person_days[after][0] - person_days[before][1]
            ).total_seconds() / 3600
            if gap < need:
                found.append({
                    "staff": person_days[before][2],
                    "name": person_days[before][2].full_name,
                    "from_day": before, "to_day": after,
                    "hours": round(max(gap, 0), 1), "required": need,
                    "text": (
                        f"{person_days[before][2].full_name}: "
                        f"{max(gap, 0):.1f} h di riposo tra il "
                        f"{before:%d/%m} e il {after:%d/%m} "
                        f"(servono almeno {need} h)"
                    ),
                })
    found.sort(key=lambda v: (v["name"].lower(), v["from_day"]))
    return found
