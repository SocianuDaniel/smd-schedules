"""Richieste di assenza: saldi, approvazione, giorni di off collegati."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import notifications, services
from .models import (
    DayOff, LeaveBalance, ShiftToReassign, TimeOffRequest, WorkShift,
)


def permission_hours(request):
    """Ore di un permesso: quelle indicate, oppure (giorno intero) quelle
    gia' contate all'approvazione o, in attesa, la stima di oggi."""
    if request.hours:
        return request.hours
    if request.credit_hours is not None:
        return request.credit_hours
    return _whole_day_hours(request)


def _whole_day_hours(request):
    """Giorno intero: le ore dei turni gia' programmati, altrimenti le ore
    di un giorno lavorativo del contratto."""
    day = request.start_date
    scheduled = sum(
        (shift.net_hours for shift in shifts_in_day(request, day)),
        Decimal(0),
    )
    if scheduled:
        return scheduled
    contracts = services.contracts_between(
        request.company, day, day
    ).get(request.staff_id, [])
    return services.default_day_hours(contracts, day) or Decimal(0)


def shifts_in_day(request, day):
    start = services.day_bounds(day, request.company.tz)[0]
    end = services.day_bounds(
        day + timedelta(days=1), request.company.tz
    )[0]
    return WorkShift.objects.filter(
        staff=request.staff, start_at__gte=start, start_at__lt=end
    )


def days_of(request):
    day = request.start_date
    while day <= request.end_date:
        yield day
        day += timedelta(days=1)


def _working_days(person, first, last):
    """Giorni tra due date (inclusi) che non sono giorni di riposo."""
    contracts = services.contracts_between(
        person.company, first, last
    ).get(person.pk, [])
    total = 0
    day = first
    while day <= last:
        _, rest, _ = services.terms_for_day(contracts, day)
        if day.weekday() not in rest:
            total += 1
        day += timedelta(days=1)
    return total


def usage(person, year, statuses=(TimeOffRequest.APPROVED,)):
    """(giorni di ferie, ore di permesso) usati nell'anno."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    requests = TimeOffRequest.objects.filter(
        staff=person, status__in=statuses,
        kind__in=(TimeOffRequest.VACATION, TimeOffRequest.PERMISSION),
        start_date__lte=last, end_date__gte=first,
    )
    vacation = Decimal(0)
    hours = Decimal(0)
    for item in requests:
        if item.kind == TimeOffRequest.PERMISSION:
            hours += permission_hours(item)
        else:
            vacation += _working_days(
                person, max(item.start_date, first), min(item.end_date, last)
            )
    return vacation, hours


def balance(person, year):
    """Totali, usati (approvati), in attesa e rimasti per l'anno."""
    saved = LeaveBalance.objects.filter(staff=person, year=year).first()
    vacation_total = saved.vacation_days if saved else Decimal(0)
    hours_total = saved.permission_hours if saved else Decimal(0)
    vac_used, hours_used = usage(person, year)
    vac_wait, hours_wait = usage(
        person, year, statuses=(TimeOffRequest.PENDING,)
    )
    return {
        "year": year,
        "set": saved is not None,
        "vacation_total": vacation_total,
        "vacation_used": vac_used,
        "vacation_pending": vac_wait,
        "vacation_left": vacation_total - vac_used,
        "hours_total": hours_total,
        "hours_used": hours_used,
        "hours_pending": hours_wait,
        "hours_left": hours_total - hours_used,
    }


def balances_to_renew(company, today):
    """Saldi dell'anno scorso di chi non ha ancora quelli di quest'anno.

    Solo persone attive e ancora in azienda, e solo chi l'anno scorso aveva
    dei totali: chi non usa i saldi non riceve avvisi.
    """
    return list(
        LeaveBalance.objects.filter(
            company=company, year=today.year - 1, staff__is_active=True,
        ).filter(
            Q(staff__end_date__isnull=True) | Q(staff__end_date__gte=today),
            Q(vacation_days__gt=0) | Q(permission_hours__gt=0),
        ).exclude(
            staff__in=LeaveBalance.objects.filter(
                company=company, year=today.year
            ).values("staff")
        ).select_related("staff").order_by(
            "staff__first_name", "staff__last_name", "staff_id"
        )
    )


def renew_balances(company, today):
    """Copia su quest'anno i totali dell'anno scorso, senza i residui.

    Non tocca i saldi gia' impostati. Restituisce quante persone.
    """
    rows = balances_to_renew(company, today)
    LeaveBalance.objects.bulk_create([
        LeaveBalance(
            company=company, staff=row.staff, year=today.year,
            vacation_days=row.vacation_days,
            permission_hours=row.permission_hours,
        ) for row in rows
    ], ignore_conflicts=True)
    return len(rows)


def shifts_in_conflict(request):
    """Turni gia' pianificati nei giorni di un'assenza che toglie il lavoro."""
    if not request.removes_work:
        return WorkShift.objects.none()
    company = request.company
    start = services.day_bounds(request.start_date, company.tz)[0]
    end = services.day_bounds(
        request.end_date + timedelta(days=1), company.tz
    )[0]
    return WorkShift.objects.filter(
        staff=request.staff, start_at__gte=start, start_at__lt=end
    )


def _turni(count):
    return f"{count} turno" if count == 1 else f"{count} turni"


def warnings(request, with_shifts=True):
    """Avvisi per il titolare prima dell'approvazione."""
    found = []
    count = shifts_in_conflict(request).count() if with_shifts else 0
    if count:
        found.append(
            f"{request.staff} ha {_turni(count)} in questi giorni: "
            "con l'approvazione verranno cancellati e segnati da "
            "riassegnare."
        )
    if request.kind in (TimeOffRequest.VACATION, TimeOffRequest.PERMISSION):
        year = request.start_date.year
        info = balance(request.staff, year)
        if request.kind == TimeOffRequest.VACATION:
            need = Decimal(_working_days(
                request.staff, request.start_date, request.end_date
            ))
            if need > info["vacation_left"]:
                found.append(
                    f"Ferie: richiesti {need:g} giorni, ne restano "
                    f"{info['vacation_left']:g}."
                )
        else:
            need = permission_hours(request)
            if need > info["hours_left"]:
                found.append(
                    f"Permessi: richieste {float(need):g} ore, ne restano "
                    f"{float(info['hours_left']):g}."
                )
    return found


def _cancel_shifts(request):
    """Cancella i turni nei giorni di assenza e li segna da riassegnare."""
    shifts = list(shifts_in_conflict(request))
    for shift in shifts:
        ShiftToReassign.objects.create(
            company=request.company, staff=request.staff,
            location=shift.location, request=request,
            start_at=shift.start_at, end_at=shift.end_at,
            break_minutes=shift.break_minutes, job_title=shift.job_title,
            task=shift.task,
        )
        shift.delete()
    return len(shifts)


def to_reassign(company):
    return ShiftToReassign.objects.filter(
        company=company, resolved_at__isnull=True
    ).select_related("staff", "location", "request")


@transaction.atomic
def approve(request, note="", by_owner_entry=False):
    """Approva e mette in off i giorni. Restituisce gli avvisi.

    Avvisa la persona (campanella ed email); con `by_owner_entry` il testo
    dice che l'ha registrata il titolare.
    """
    if request.status != TimeOffRequest.PENDING:
        return None
    found = warnings(request, with_shifts=False)
    if request.is_whole_day_permission:
        # Le ore si fissano ora, prima che i turni del giorno vengano tolti.
        request.credit_hours = _whole_day_hours(request)
    cancelled = _cancel_shifts(request)
    if cancelled:
        found.insert(0, (
            f"URGENTE: cancellati {_turni(cancelled)} di {request.staff}, "
            "da riassegnare."
        ))
    request.status = TimeOffRequest.APPROVED
    request.decision_note = note
    request.decided_at = timezone.now()
    request.save()
    if request.removes_work:
        for day in days_of(request):
            DayOff.objects.get_or_create(
                company=request.company, staff=request.staff, date=day,
                defaults={"request": request},
            )
    notifications.request_decided(
        request, cancelled_shifts=cancelled, by_owner_entry=by_owner_entry
    )
    return found


@transaction.atomic
def reject(request, note=""):
    if request.status != TimeOffRequest.PENDING:
        return False
    request.status = TimeOffRequest.REJECTED
    request.decision_note = note
    request.decided_at = timezone.now()
    request.save()
    notifications.request_decided(request)
    return True


@transaction.atomic
def cancel(request, note="", notify_staff=True):
    """Annulla una richiesta in attesa o gia' approvata (toglie gli off)."""
    if not request.is_open:
        return False
    request.days_off.all().delete()
    request.status = TimeOffRequest.CANCELLED
    if note:
        request.decision_note = note
    request.decided_at = timezone.now()
    request.save()
    if notify_staff:
        notifications.request_decided(request)
    return True


def pending_count(company):
    return company.time_off_requests.filter(
        status=TimeOffRequest.PENDING
    ).count()
