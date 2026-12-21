"""Dati per i grafici dei profili (ciambelle e barre in HTML/CSS)."""
from datetime import timedelta

from . import leave, plans, services
from .models import TimeOffRequest

BRAND = "#6366f1"
SOFT = "#c7d2fe"
EMPTY = "#e2e8f0"
RED = "#ef4444"
GREEN = "#22c55e"
AMBER = "#f59e0b"


def donut(parts):
    """CSS `conic-gradient` da una lista [(valore, colore)].

    Cio' che manca per arrivare al totale resta grigio.
    """
    total = sum(max(value, 0) for value, _ in parts)
    if total <= 0:
        return f"conic-gradient({EMPTY} 0 100%)"
    stops, start = [], 0.0
    for value, color in parts:
        if value <= 0:
            continue
        end = start + value / total * 100
        stops.append(f"{color} {start:.2f}% {end:.2f}%")
        start = end
    return "conic-gradient(" + ", ".join(stops) + ")"


def _amount(value):
    return float(value)


def _bars(weeks):
    """Aggiunge a ogni settimana le altezze in percentuale."""
    scale = max(
        [w["hours"] for w in weeks]
        + [w["contract"] or 0 for w in weeks] + [1]
    )
    for week in weeks:
        week["height"] = round(week["hours"] / scale * 100, 1)
        week["contract_line"] = (
            round(week["contract"] / scale * 100, 1)
            if week["contract"] else None
        )
    return weeks


def _mondays(today, count):
    first = services.monday_of(today)
    return [first - timedelta(days=7 * i) for i in range(count - 1, -1, -1)]


def staff_charts(company, person, today, weeks=6):
    """Ferie, permessi e ore delle ultime settimane di un dipendente."""
    bal = leave.balance(person, today.year)
    vac_total = _amount(bal["vacation_total"])
    hrs_total = _amount(bal["hours_total"])
    series = []
    for monday in _mondays(today, weeks):
        row = next(
            (r for r in services.week_grid(
                 company, monday, confirmed_only=True)["rows"]
             if r["staff"].pk == person.pk), None,
        )
        series.append({
            "label": f"{monday:%d/%m}",
            "hours": _amount(row["hours"]) if row else 0.0,
            "contract": (
                _amount(row["contract"]) if row and row["contract"] else None
            ),
            "over": _amount(row["overtime"]) if row else 0.0,
            "is_current": monday == services.monday_of(today),
        })
    return {
        "balance": bal,
        "vacation_style": donut([
            (_amount(bal["vacation_used"]), BRAND),
            (_amount(bal["vacation_pending"]), SOFT),
        ] + ([(max(vac_total - _amount(bal["vacation_used"])
                   - _amount(bal["vacation_pending"]), 0), EMPTY)]
             if vac_total else [])),
        "vacation_has_total": vac_total > 0,
        "hours_style": donut([
            (_amount(bal["hours_used"]), BRAND),
            (_amount(bal["hours_pending"]), SOFT),
        ] + ([(max(hrs_total - _amount(bal["hours_used"])
                   - _amount(bal["hours_pending"]), 0), EMPTY)]
             if hrs_total else [])),
        "hours_has_total": hrs_total > 0,
        "weeks": _bars(series),
        "month_total": sum(w["hours"] for w in series),
    }


def owner_charts(company, today, weeks=6):
    """Dipendenti, sedi, ore e richieste dell'azienda."""
    staff_count = company.staff.filter(is_active=True).count()
    staff_limit = plans.limit(company, "max_staff")
    location_count = company.owner.locations.count()
    location_limit = plans.limit(company, "max_locations")
    series = []
    for monday in _mondays(today, weeks):
        grid = services.week_grid(company, monday)
        series.append({
            "label": f"{monday:%d/%m}",
            "hours": _amount(grid["total_hours"]),
            "contract": (
                _amount(sum((r["contract"] for r in grid["rows"]
                             if r["contract"]), 0)) or None
            ),
            "over": _amount(sum((r["overtime"] for r in grid["rows"]), 0)),
            "is_current": monday == services.monday_of(today),
        })
    requests = TimeOffRequest.objects.filter(
        company=company, start_date__year=today.year
    )
    counts = {
        key: requests.filter(status=key).count()
        for key in (TimeOffRequest.APPROVED, TimeOffRequest.PENDING,
                    TimeOffRequest.REJECTED)
    }
    return {
        "staff_count": staff_count,
        "staff_limit": staff_limit,
        "staff_style": donut(
            [(staff_count, BRAND),
             (max((staff_limit or 0) - staff_count, 0), EMPTY)]
        ) if staff_limit else donut([(1, BRAND)]),
        "location_count": location_count,
        "location_limit": location_limit,
        "location_style": donut(
            [(location_count, BRAND),
             (max((location_limit or 0) - location_count, 0), EMPTY)]
        ) if location_limit else donut([(1, BRAND)]),
        "weeks": _bars(series),
        "request_counts": counts,
        "request_total": sum(counts.values()),
        "request_style": donut([
            (counts[TimeOffRequest.APPROVED], GREEN),
            (counts[TimeOffRequest.PENDING], AMBER),
            (counts[TimeOffRequest.REJECTED], RED),
        ]),
        "plan": plans.PLANS.get(company.plan, plans.PLANS[plans.DEFAULT_PLAN])
        ["label"],
    }
