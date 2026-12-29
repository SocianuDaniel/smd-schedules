"""Statistiche sui dipendenti: straordinari, domeniche, assenze, riposi.

Tutto si calcola sulle ultime N settimane (compresa quella in corso) a
partire dalla griglia settimanale, la stessa che vede il titolare. Le soglie
degli avvisi sono costanti qui sotto.
"""
from datetime import timedelta

from . import rest, services
from .models import TimeOffRequest

PERIODS = (4, 8, 12, 26)
DEFAULT_WEEKS = 12

# Le soglie degli avvisi sono impostazioni dell'azienda (campi `stats_*`).


def parse_weeks(value):
    try:
        weeks = int(value)
    except (TypeError, ValueError):
        return DEFAULT_WEEKS
    return weeks if weeks in PERIODS else DEFAULT_WEEKS


def _is_outlier(value, values, minimum, times):
    """Valore alto rispetto ai colleghi (e non solo in assoluto).

    `values` sono i valori di tutto il gruppo, compreso `value`: il
    confronto e' con la media degli altri. Se si e' da soli non si confronta.
    """
    if value < minimum:
        return False
    others = list(values)
    others.remove(value)
    if not others:
        return False
    return value >= times * (sum(others) / len(others))


def _requests(company, first, last):
    """Richieste non annullate del periodo, per persona e tipo."""
    found = {}
    asked = TimeOffRequest.objects.filter(
        company=company, start_date__lte=last, end_date__gte=first,
    ).exclude(status=TimeOffRequest.CANCELLED)
    for req in asked:
        slot = found.setdefault(req.staff_id, {}).setdefault(
            req.kind, {"requests": 0, "days": 0}
        )
        slot["requests"] += 1
        if req.status == TimeOffRequest.APPROVED:
            slot["days"] += (
                min(req.end_date, last) - max(req.start_date, first)
            ).days + 1
    return found


def staff_stats(company, today, weeks=DEFAULT_WEEKS):
    """Righe per persona, classifiche e avvisi per il periodo."""
    this_monday = services.monday_of(today)
    mondays = [
        this_monday - timedelta(days=7 * i) for i in range(weeks - 1, -1, -1)
    ]
    first, last = mondays[0], mondays[-1] + timedelta(days=6)
    grids = [services.week_grid(company, monday) for monday in mondays]
    contracts = services.contracts_between(company, first, last)
    absences = _requests(company, first, last)

    people = list(company.staff.filter(is_active=True))
    rows = []
    for person in people:
        hours = overtime = contract_hours = planned_hours = 0.0
        days = []  # (giorno, ha lavorato) fino a oggi
        sundays = []  # (domenica, lavorata, con contratto)
        for monday, grid in zip(mondays, grids):
            row = next(
                (r for r in grid["rows"] if r["staff"].pk == person.pk), None
            )
            if row is not None:
                hours += float(row["hours"])
                overtime += float(row["overtime"])
                # Il contratto conta solo nelle settimane pianificate, cosi'
                # il saldo non si riempie di settimane ancora vuote.
                if row["hours"] or row["absence"]:
                    contract_hours += float(row["contract"] or 0)
                    planned_hours += float(row["hours"] + row["absence"])
            for index in range(7):
                day = monday + timedelta(days=index)
                if day > today:
                    continue
                cell = row["cells"][index] if row else None
                worked = bool(cell and cell["shifts"])
                days.append((day, worked))
                if index == 6:
                    employed = (
                        cell is not None and not cell["ended"]
                        and services.terms_for_day(
                            contracts.get(person.pk, []), day
                        )[0] is not None
                    )
                    sundays.append((day, worked, employed))

        # domeniche di fila lavorate, a ritroso dall'ultima gia' passata
        streak = 0
        last_free = None
        for day, worked, employed in reversed(sundays):
            if not employed:
                break
            if worked:
                streak += 1
            else:
                last_free = day
                break

        run = best_run = 0
        for _, worked in days:
            run = run + 1 if worked else 0
            best_run = max(best_run, run)

        mine = absences.get(person.pk, {})
        rows.append({
            "staff": person,
            "name": person.full_name,
            "hours": round(hours, 1),
            "contract_hours": round(contract_hours, 1),
            "balance": round(planned_hours - contract_hours, 1),
            "overtime": round(overtime, 1),
            "overtime_week": round(overtime / weeks, 1),
            "sunday_streak": streak,
            "last_free_sunday": last_free,
            "days_in_a_row": best_run,
            "sick": mine.get("sick", {"requests": 0, "days": 0}),
            "off": mine.get("off", {"requests": 0, "days": 0}),
            "permission": mine.get("permission", {"requests": 0, "days": 0}),
            "vacation": mine.get("vacation", {"requests": 0, "days": 0}),
            "alerts": [],
        })

    sick_values = [r["sick"]["requests"] for r in rows]
    off_values = [
        r["off"]["requests"] + r["permission"]["requests"] for r in rows
    ]
    alerts = []
    sunday_limit = company.stats_sunday_streak
    days_limit = company.stats_days_in_row
    overtime_limit = float(company.stats_overtime_week)
    absence_min = company.stats_absence_min
    absence_times = float(company.stats_absence_times)

    def alert(row, level, text):
        row["alerts"].append(text)
        alerts.append({"staff": row["staff"], "name": row["name"],
                       "level": level, "text": text})

    for row in rows:
        if row["sunday_streak"] > sunday_limit:
            alert(row, "danger",
                  f"{row['sunday_streak']} domeniche di fila lavorate")
        if row["days_in_a_row"] >= days_limit:
            alert(row, "danger",
                  f"{row['days_in_a_row']} giorni di fila senza riposo")
        if row["overtime_week"] >= overtime_limit:
            alert(row, "warning",
                  f"{row['overtime']:g} h di straordinario "
                  f"(circa {row['overtime_week']:g} h a settimana)")
        if _is_outlier(
                row["sick"]["requests"], sick_values, absence_min,
                absence_times):
            alert(row, "warning",
                  f"{row['sick']['requests']} richieste di malattia, "
                  "molte rispetto al gruppo")
        count = row["off"]["requests"] + row["permission"]["requests"]
        if _is_outlier(count, off_values, absence_min, absence_times):
            alert(row, "warning",
                  f"{count} richieste di off o permessi, "
                  "molte rispetto al gruppo")
    by_person = {}
    for item in rest.violations(company, first, min(last, today)):
        by_person.setdefault(item["staff"].pk, []).append(item)
    for row in rows:
        mine = by_person.get(row["staff"].pk, [])
        if mine:
            alert(row, "warning",
                  f"{len(mine)} riposi sotto le {company.rest_daily_hours} h "
                  f"(o le {company.rest_weekly_hours} h con un solo giorno "
                  "libero) tra un turno e l'altro")
    alerts.sort(key=lambda a: (a["level"] != "danger", a["name"].lower()))

    def ranking(key, minimum=0, limit=5):
        ranked = sorted(rows, key=lambda r: (-key(r), r["name"].lower()))
        ranked = [r for r in ranked if key(r) > minimum][:limit]
        top = max([key(r) for r in ranked] + [1])
        return [
            {"name": r["name"], "value": key(r),
             "width": round(key(r) / top * 100)}
            for r in ranked
        ]

    return {
        "weeks": weeks,
        "first": first,
        "last": min(last, today),
        "rows": sorted(rows, key=lambda r: r["name"].lower()),
        "alerts": alerts,
        "rank_overtime": ranking(lambda r: r["overtime"]),
        "rank_sundays": ranking(lambda r: r["sunday_streak"]),
        "rank_sick": ranking(lambda r: r["sick"]["requests"]),
        "rank_off": ranking(
            lambda r: r["off"]["requests"] + r["permission"]["requests"]
        ),
        "rank_days": ranking(lambda r: r["days_in_a_row"], minimum=1),
        "periods": PERIODS,
        "sunday_alert": sunday_limit,
        "limits": {
            "sunday": sunday_limit, "days": days_limit,
            "overtime": overtime_limit, "absence_min": absence_min,
            "absence_times": absence_times,
        },
    }
