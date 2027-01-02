import json
import os
from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import (
    access, charts, dayplan, daytemplates, leave, notifications, plans,
    publishing, rest, services, swaps,
)
from .forms import (
    ContractForm, LeaveBalanceForm, OwnerTimeOffForm, ShiftForm, StaffForm,
    SwapForm, TaskForm, TimeOffForm,
)
from .models import (
    WEEKDAYS, Contract, DayConfirmation, LeaveBalance, Notification,
    ScheduleLog, ShiftToReassign, ShiftSwap, StaffMember, Task,
    TimeOffRequest, WorkShift,
)
from .swaps import SwapError


def company_required(view):
    """Login obbligatorio e azienda dell'utente in `request.company`.

    Ogni vista cerca i dati solo dentro questa azienda: e' il controllo
    che impedisce di vedere o modificare quelli di altri.
    """
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        company = services.get_or_create_company(request.user)
        if company is None:
            messages.error(request, "Questo account non gestisce un'azienda.")
            return redirect("home:home")
        request.company = company
        services.close_ended_staff(company)
        plans.check_expiry(company)
        return view(request, *args, **kwargs)
    return wrapper


def planner_required(view):
    """Titolare, oppure preposto: un dipendente abilitato a pianificare
    alcune sedi (piani Pro e Business).

    Imposta `request.company`, `request.manager` (None per il titolare),
    `request.scope_locations` (le sedi che puo' pianificare) e
    `request.scope_staff` (le persone di quelle sedi). Ogni vista cerca
    i dati solo dentro questi limiti.
    """
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        company = services.get_or_create_company(request.user)
        if company is not None:
            request.company = company
            request.manager = None
            request.scope_locations = list(
                company.owner.locations.order_by("name", "id")
            )
            request.scope_staff = company.staff.all()
            services.close_ended_staff(company)
            plans.check_expiry(company)
            return view(request, *args, **kwargs)
        person = StaffMember.objects.filter(
            user=request.user, is_active=True
        ).select_related("company").first()
        places = (
            list(person.manages.order_by("name", "id"))
            if person is not None
            and plans.allows(person.company, "managers") else []
        )
        if not places:
            messages.error(request, "Non hai accesso a questa pagina.")
            return redirect("home:home")
        request.company = person.company
        request.manager = person
        request.staff = person
        request.scope_locations = places
        request.scope_staff = services.staff_in_locations(
            person.company, places
        )
        services.close_ended_staff(person.company)
        return view(request, *args, **kwargs)
    return wrapper


def _form_scope(request):
    """Limiti per i form dei turni: nessuno per il titolare."""
    if request.manager is None:
        return {}
    return {
        "locations": request.company.owner.locations.filter(
            pk__in=[place.pk for place in request.scope_locations]
        ),
        "people": request.scope_staff,
    }


def staff_required(view):
    """Area del dipendente: serve un account collegato a una scheda attiva.

    `request.staff` e' la sua scheda e `request.company` la sua azienda:
    le viste mostrano solo i dati di quella persona.
    """
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        services.close_ended_staff()
        person = StaffMember.objects.filter(
            user=request.user, is_active=True
        ).select_related("company").first()
        if person is None:
            messages.error(request, "Questo account non e' un dipendente.")
            return redirect("home:home")
        request.staff = person
        request.company = person.company
        return view(request, *args, **kwargs)
    return wrapper


def _week_url(day, location=None):
    monday = services.monday_of(day)
    url = f"{reverse('scheduling:week')}?week={monday.isoformat()}"
    if location is not None:
        url += f"&location={location.pk}"
    return url


def _week_filter(request, source):
    """Sedi tra cui scegliere, la sede scelta (o None) e l'elenco di sedi
    con cui filtrare (None = tutte)."""
    places = list(request.scope_locations)
    value = str(source.get("location", ""))
    chosen = next((p for p in places if str(p.pk) == value), None)
    if chosen:
        return places, chosen, [chosen]
    # Il titolare senza scelta vede tutto; il preposto le sue sedi.
    return places, None, (places if request.manager else None)


def _shift_week_url(shift, company):
    """Settimana che contiene il giorno di lavoro del turno."""
    return _week_url(services.business_day(shift.start_at, company.tz))


def _day_url(day, location=None):
    url = f"{reverse('scheduling:day')}?date={day.isoformat()}"
    if location is not None:
        url += f"&location={location.pk}"
    return url


@planner_required
def week(request):
    monday = services.parse_week(request.GET.get("week"))
    places, chosen, only = _week_filter(request, request.GET)
    grid = services.week_grid(request.company, monday, locations=only)
    context = {
        "company": request.company,
        "monday": monday,
        "sunday": monday + timedelta(days=6),
        "grid": grid,
        "places": places,
        "show_places": len(places) > 1,
        "place": chosen,
        "all_url": _week_url(monday),
        "place_urls": [(p, _week_url(monday, p)) for p in places],
        "prev_url": _week_url(monday - timedelta(days=7), chosen),
        "next_url": _week_url(monday + timedelta(days=7), chosen),
        "today_url": _week_url(date.today(), chosen),
        "today": timezone.localdate(timezone=request.company.tz),
        "has_staff": request.company.staff.filter(is_active=True).exists(),
        "rest_alerts": rest.violations(
            request.company, monday, monday + timedelta(days=6),
            staff=request.scope_staff,
        ),
        "to_reassign": leave.to_reassign(request.company).filter(
            staff__in=request.scope_staff
        ).count(),
    }
    return render(request, "scheduling/week.html", context)


def _initial_from_query(request):
    initial = {}
    if request.GET.get("date"):
        initial["date"] = request.GET["date"]
    if request.GET.get("staff", "").isdigit():
        initial["staff"] = int(request.GET["staff"])
    return initial


LOCKED = (
    "Gli orari di questo giorno sono confermati: riaprili dal planner "
    "giornaliero per modificarli."
)


def _locked(company, location_id, moment):
    """True se il giorno di lavoro di quell'istante e' gia' confermato."""
    day = services.business_day(moment, company.tz)
    return DayConfirmation.objects.filter(
        company=company, location_id=location_id, date=day
    ).exists()


def _warn_rest(request, shift):
    """Avviso (non un blocco) se il turno lascia un riposo troppo breve."""
    day = services.business_day(shift.start_at, request.company.tz)
    for item in rest.violations(
        request.company, day, day, staff=[shift.staff]
    ):
        messages.warning(request, item["text"] + ".")


@planner_required
def shift_create(request):
    form = ShiftForm(
        request.POST or None,
        company=request.company,
        initial=_initial_from_query(request),
        **_form_scope(request),
    )
    if request.method == "POST" and form.is_valid():
        new = form.instance
        if _locked(request.company, new.location_id, new.start_at):
            form.add_error(None, LOCKED)
        else:
            shift = form.save()
            messages.success(request, "Turno salvato.")
            _warn_rest(request, shift)
            return redirect(_shift_week_url(shift, request.company))
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": "Nuovo turno",
        "back_url": reverse("scheduling:week"),
    })


@planner_required
def shift_edit(request, pk):
    shift = get_object_or_404(
        WorkShift, pk=pk, company=request.company,
        location__in=request.scope_locations,
    )
    old = (shift.location_id, shift.start_at)
    form = ShiftForm(
        request.POST or None, company=request.company, instance=shift,
        **_form_scope(request),
    )
    if request.method == "POST" and form.is_valid():
        new = form.instance
        if (_locked(request.company, *old)
                or _locked(request.company, new.location_id, new.start_at)):
            form.add_error(None, LOCKED)
        else:
            shift = form.save()
            messages.success(request, "Turno aggiornato.")
            _warn_rest(request, shift)
            return redirect(_shift_week_url(shift, request.company))
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": "Modifica turno",
        "back_url": reverse("scheduling:week"),
        "delete_url": reverse("scheduling:shift-delete", args=[shift.pk]),
    })


@planner_required
def shift_delete(request, pk):
    shift = get_object_or_404(
        WorkShift, pk=pk, company=request.company,
        location__in=request.scope_locations,
    )
    start = shift.start_at.astimezone(request.company.tz)
    back = _shift_week_url(shift, request.company)
    if request.method == "POST":
        if _locked(request.company, shift.location_id, shift.start_at):
            messages.error(request, LOCKED)
            return redirect(back)
        shift.delete()
        messages.success(request, "Turno eliminato.")
        return redirect(back)
    return render(request, "scheduling/confirm_delete.html", {
        "title": "Eliminare questo turno?",
        "detail": f"{shift.staff}, {start:%d/%m/%Y %H:%M}",
        "back_url": back,
    })


@planner_required
@require_POST
def day_off(request):
    """Mette o toglie l'off di una persona in un giorno (dalla settimana)."""
    monday = services.parse_week(request.POST.get("week"))
    person = None
    if request.POST.get("staff", "").isdigit():
        person = request.scope_staff.filter(
            pk=int(request.POST["staff"])
        ).first()
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
    except ValueError:
        day = None
    action = request.POST.get("action")

    if person is None or day is None or action not in ("set", "clear"):
        messages.error(request, "Richiesta non valida.")
        return redirect(_week_url(monday))

    error = services.set_day_off(request.company, person, day, action == "set")
    if error:
        messages.error(request, error)
    else:
        notifications.schedule_changed(request.company, person, day)
    return redirect(_week_url(day))


@planner_required
@require_POST
def copy_week(request):
    monday = services.parse_week(request.POST.get("week"))
    _, chosen, only = _week_filter(request, request.POST)
    target = monday + timedelta(days=7)
    if publishing.confirmed_set(
        request.company, target, target + timedelta(days=6)
    ):
        messages.error(
            request,
            "La settimana successiva ha giorni gia' confermati: riaprili "
            "prima di copiare i turni.",
        )
        return redirect(_week_url(monday, chosen))
    copied, skipped = services.copy_week(request.company, monday, only)
    if copied:
        messages.success(
            request, f"Copiati {copied} turni sulla settimana successiva."
        )
    else:
        messages.error(request, "Nessun turno copiato.")
    if skipped:
        messages.error(
            request,
            f"{skipped} turni non sono stati copiati perche' in conflitto "
            "con turni gia' presenti o con giorni di off.",
        )
    return redirect(_week_url(monday + timedelta(days=7), chosen))


def _pick_location(locations, value):
    """La sede richiesta se e' dell'azienda, altrimenti la prima."""
    if value and str(value).isdigit():
        for location in locations:
            if location.pk == int(value):
                return location
    return locations[0]


@planner_required
def day(request):
    """Pianificazione di un giorno con la timeline."""
    company = request.company
    chosen = services.parse_day(request.GET.get("date"), company)
    locations = list(request.scope_locations)
    location = _pick_location(locations, request.GET.get("location"))

    return render(request, "scheduling/day.html", {
        "company": company,
        "day": chosen,
        "day_name": services.DAY_NAMES[chosen.weekday()],
        "plan": dayplan.day_data(company, chosen, location),
        "asset_version": _asset_version(),
        "locations": locations,
        "location": location,
        "show_locations": len(locations) > 1,
        "start_hour": services.DAY_START_HOUR,
        "hours_url": reverse("scheduling:day-hours"),
        "open_choices": range(
            services.DAY_START_HOUR, services.DAY_START_HOUR + 24),
        "close_choices": [
            (hour, f"{hour % 24:02d}:00"
             + (" (giorno dopo)" if hour > 24 else ""))
            for hour in range(
                services.DAY_START_HOUR + 1, services.DAY_START_HOUR + 25)
        ],
        "prev_url": _day_url(chosen - timedelta(days=1), location),
        "next_url": _day_url(chosen + timedelta(days=1), location),
        "today_url": reverse("scheduling:day"),
        "week_url": _week_url(chosen),
        "save_url": reverse("scheduling:day-save"),
        "template_save_url": reverse("scheduling:template-save"),
        "template_delete_url": reverse("scheduling:template-delete"),
        "print_url": _day_url(chosen, location).replace(
            reverse("scheduling:day"), reverse("scheduling:day-print"), 1),
        "has_staff": company.staff.filter(is_active=True).exists(),
        "confirmation": DayConfirmation.objects.filter(
            company=company, location=location, date=chosen
        ).select_related("confirmed_by").first(),
        "confirm_url": reverse("scheduling:day-confirm"),
        "reopen_url": reverse("scheduling:day-reopen"),
        "log_url": reverse("scheduling:schedule-log"),
    })


@planner_required
@require_POST
def day_hours(request):
    """Imposta (o toglie) l'orario di apertura e chiusura di un giorno."""
    company = request.company
    chosen = services.parse_day(request.POST.get("date"), company)
    locations = list(request.scope_locations)
    location = _pick_location(locations, request.POST.get("location"))
    back = redirect(_day_url(chosen, location))
    if request.POST.get("action") == "reset":
        dayplan.reset_day_hours(company, chosen, location)
        messages.success(request, "Orario del giorno ripristinato: 24 ore.")
        return back
    try:
        opening = int(request.POST.get("open", ""))
        closing = int(request.POST.get("close", ""))
        dayplan.set_day_hours(company, chosen, location, opening, closing)
    except ValueError:
        messages.error(request, "Orario non valido.")
        return back
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return back
    window = dayplan.day_data(company, chosen, location)["window"]
    if window["expanded"]:
        messages.warning(
            request,
            "Ci sono turni fuori da questo orario: ho allargato la "
            f"timeline dalle {window['open'] % 24:02d}:00 alle "
            f"{window['close'] % 24:02d}:00 per mostrarli.",
        )
    else:
        messages.success(request, "Orario del giorno salvato.")
    return back


@planner_required
def day_print(request):
    """Pagina pulita da stampare con i turni salvati di un giorno."""
    company = request.company
    chosen = services.parse_day(request.GET.get("date"), company)
    locations = list(request.scope_locations)
    location = _pick_location(locations, request.GET.get("location"))
    return render(request, "scheduling/day_print.html", {
        "company": company,
        "day": chosen,
        "day_name": services.DAY_NAMES[chosen.weekday()],
        "location": location,
        "show_locations": len(locations) > 1,
        "plan": dayplan.print_data(company, chosen, location),
        "back_url": _day_url(chosen, location),
        "start_hour": services.DAY_START_HOUR,
    })


@planner_required
@require_POST
def day_save(request):
    """Salva la timeline di un giorno (JSON). Tutto o niente."""
    company = request.company

    def fail(message, status=400):
        return JsonResponse({"errors": [message]}, status=status)

    try:
        payload = json.loads(request.body)
    except ValueError:
        return fail("Richiesta non valida.")
    if not isinstance(payload, dict):
        return fail("Richiesta non valida.")

    try:
        chosen = date.fromisoformat(payload.get("date"))
    except (TypeError, ValueError):
        return fail("Data non valida.")

    location_id = payload.get("location")
    location = None
    if isinstance(location_id, int) and not isinstance(location_id, bool):
        location = next(
            (p for p in request.scope_locations if p.pk == location_id), None
        )
    if location is None:
        return fail("Sede non valida.", status=404)

    try:
        publishing.ensure_editable(company, location, chosen)
    except publishing.PublishError as error:
        return fail(str(error), status=409)
    try:
        data = dayplan.save_day(company, chosen, location, payload)
    except dayplan.PlanError as error:
        return JsonResponse({"errors": error.errors}, status=400)
    return JsonResponse(data)


def _day_target(request):
    """Giorno e sede di un POST dal planner: (giorno, sede) o (None, None)."""
    try:
        chosen = date.fromisoformat(request.POST.get("date", ""))
    except ValueError:
        return None, None
    locations = list(request.scope_locations)
    return chosen, _pick_location(locations, request.POST.get("location"))


@planner_required
@require_POST
def day_confirm(request):
    """Conferma gli orari del giorno: da ora i dipendenti li vedono."""
    chosen, location = _day_target(request)
    if chosen is None:
        messages.error(request, "Giorno non valido.")
        return redirect("scheduling:day")
    if publishing.confirm(request.company, location, chosen, request.user):
        messages.success(
            request,
            "Orari confermati: i dipendenti li vedono e sono stati avvisati.",
        )
    return redirect(_day_url(chosen, location))


@planner_required
@require_POST
def day_reopen(request):
    """Riapre il giorno per modificarlo: i dipendenti non lo vedono finche'
    non viene confermato di nuovo."""
    chosen, location = _day_target(request)
    if chosen is None:
        messages.error(request, "Giorno non valido.")
        return redirect("scheduling:day")
    if publishing.reopen(request.company, location, chosen, request.user):
        messages.info(
            request,
            "Pianificazione riaperta: i dipendenti non vedono questo giorno "
            "finche' non lo confermi di nuovo.",
        )
    return redirect(_day_url(chosen, location))


@planner_required
@require_POST
def week_confirm(request):
    """Conferma tutti i giorni della settimana che hanno dei turni."""
    monday = services.parse_week(request.POST.get("week"))
    _, chosen, only = _week_filter(request, request.POST)
    count = publishing.confirm_week(
        request.company, monday, request.user, only
    )
    if count:
        messages.success(
            request,
            f"Confermati {count} giorni: i dipendenti sono stati avvisati.",
        )
    else:
        messages.info(request, "Non ci sono giorni da confermare.")
    return redirect(_week_url(monday, chosen))


@planner_required
@require_POST
def week_reopen(request):
    """Riapre tutti i giorni confermati della settimana."""
    monday = services.parse_week(request.POST.get("week"))
    _, chosen, only = _week_filter(request, request.POST)
    count = publishing.reopen_week(
        request.company, monday, request.user, only
    )
    if count:
        messages.info(
            request,
            f"Riaperti {count} giorni: i dipendenti non li vedono finche' "
            "non li confermi di nuovo.",
        )
    else:
        messages.info(request, "Non ci sono giorni confermati da riaprire.")
    return redirect(_week_url(monday, chosen))


@company_required
def staff_stats(request):
    """Statistiche sui dipendenti: straordinari, domeniche, assenze."""
    from . import stats

    company = request.company
    today = timezone.localdate(timezone=company.tz)
    weeks = stats.parse_weeks(request.GET.get("weeks"))
    return render(request, "scheduling/stats.html", {
        "company": company,
        "stats": stats.staff_stats(company, today, weeks),
    })


@company_required
def schedule_log(request):
    """Registro delle conferme e delle riaperture."""
    entries = ScheduleLog.objects.filter(company=request.company)[:300]
    return render(request, "scheduling/schedule_log.html", {
        "company": request.company, "entries": entries,
        "show_locations": request.company.owner.locations.count() > 1,
    })


def _asset_version():
    """Cambia quando cambiano i file JS: il browser li ricarica sempre."""
    newest = 0
    for name in ("timeline.js", "day.js"):
        path = finders.find(f"scheduling/js/{name}")
        if path:
            newest = max(newest, int(os.path.getmtime(path)))
    return newest


def _template_request(request):
    """Legge il JSON di una richiesta sui template e la sede scelta."""
    try:
        payload = json.loads(request.body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise daytemplates.TemplateError("Richiesta non valida.")
    return payload


@company_required
@require_POST
def template_save(request):
    """Crea un template dai turni salvati di un giorno (JSON)."""
    company = request.company
    try:
        payload = _template_request(request)
        try:
            chosen = date.fromisoformat(payload.get("date"))
        except (TypeError, ValueError):
            raise daytemplates.TemplateError("Data non valida.")
        location_id = payload.get("location")
        location = None
        if isinstance(location_id, int) and not isinstance(location_id, bool):
            location = request.company.owner.locations.filter(
                pk=location_id
            ).first()
        if location is None:
            raise daytemplates.TemplateError("Sede non valida.", status=404)
        templates = daytemplates.save_from_day(
            company, payload.get("name"), chosen, location,
            replace=payload.get("replace") is True,
        )
    except daytemplates.TemplateError as error:
        return JsonResponse({"errors": [error.message]}, status=error.status)
    return JsonResponse({"templates": templates})


@company_required
@require_POST
def template_delete(request):
    try:
        payload = _template_request(request)
        template_id = payload.get("id")
        if not isinstance(template_id, int) or isinstance(template_id, bool):
            raise daytemplates.TemplateError("Template non valido.")
        templates = daytemplates.delete(request.company, template_id)
    except daytemplates.TemplateError as error:
        return JsonResponse({"errors": [error.message]}, status=error.status)
    return JsonResponse({"templates": templates})


@company_required
def staff_list(request):
    company = request.company
    staff = list(company.staff.select_related("user"))
    today = timezone.now().astimezone(company.tz).date()
    services.staff_contracts(company, staff, today)
    return render(request, "scheduling/staff_list.html", {
        "staff": staff,
        "company": company,
        "active_count": sum(1 for person in staff if person.is_active),
        "max_staff": plans.limit(company, "max_staff"),
        "plan_label": plans.label(company),
    })


@company_required
def staff_create(request):
    form = StaffForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dipendente aggiunto.")
        return redirect("scheduling:staff-list")
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": "Nuovo dipendente",
        "back_url": reverse("scheduling:staff-list"),
    })


@company_required
def staff_contracts(request, pk, contract_pk=None):
    """Contratti e variazioni di una persona: elenco, aggiunta e modifica."""
    person = get_object_or_404(StaffMember, pk=pk, company=request.company)
    editing = None
    if contract_pk is not None:
        editing = get_object_or_404(
            Contract, pk=contract_pk, staff=person, company=request.company
        )
    form = ContractForm(request.POST or None, instance=editing, staff=person)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request, "Modifiche salvate." if editing else "Aggiunto."
        )
        return redirect("scheduling:staff-contracts", pk=person.pk)
    contracts = list(person.contracts.all())
    bases = [c for c in contracts if not c.is_variation]
    for contract in contracts:
        rest = contract.rest_day_set
        if not rest and contract.is_variation:
            base = next(
                (b for b in bases if b.covers(contract.start_date)), None
            )
            rest = base.rest_day_set if base else set()
        contract.day_hours = contract.daily_hours(rest)
    return render(request, "scheduling/contracts.html", {
        "person": person,
        "contracts": [c for c in contracts if not c.is_variation],
        "variations": [c for c in contracts if c.is_variation],
        "form": form,
        "editing": editing,
        "back_url": reverse("scheduling:staff-list"),
    })


@company_required
@require_POST
def contract_delete(request, pk, contract_pk):
    contract = get_object_or_404(
        Contract, pk=contract_pk, staff_id=pk, company=request.company
    )
    contract.delete()
    messages.success(request, "Eliminato.")
    return redirect("scheduling:staff-contracts", pk=pk)


@company_required
def staff_edit(request, pk):
    person = get_object_or_404(StaffMember, pk=pk, company=request.company)
    form = StaffForm(
        request.POST or None, instance=person, company=request.company
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        if form.moved_shifts:
            count = form.moved_shifts
            messages.warning(
                request,
                f"{count} turn{'o' if count == 1 else 'i'} dopo l'ultimo "
                "giorno di lavoro: tolti e segnati da riassegnare nella "
                "dashboard.",
            )
        messages.success(request, "Dipendente aggiornato.")
        return redirect("scheduling:staff-list")
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": f"Modifica {person}",
        "back_url": reverse("scheduling:staff-list"),
    })


@company_required
@require_POST
def staff_invite(request, pk):
    person = get_object_or_404(StaffMember, pk=pk, company=request.company)
    try:
        access.invite(request, person)
    except access.InviteError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Invito inviato a {person.email}.")
    return redirect("scheduling:staff-list")


@staff_required
def my_profile(request):
    """Il dipendente modifica i propri recapiti e l'indirizzo."""
    from core.forms import StaffProfileForm

    form = StaffProfileForm(
        request.POST or None, instance=request.user
    )
    if request.method == "POST" and form.is_valid():
        user = form.save()
        person = request.staff
        # la scheda in planning segue il nome scelto dalla persona
        if user.first_name:
            person.first_name = user.first_name
            person.last_name = user.last_name
            person.save(update_fields=["first_name", "last_name"])
        wants = request.POST.get("email_notifications") == "1"
        if person.email_notifications != wants:
            person.email_notifications = wants
            person.save(update_fields=["email_notifications"])
        messages.success(request, "Profilo aggiornato.")
        return redirect("scheduling:my-profile")
    today = timezone.localdate(timezone=request.company.tz)
    return render(request, "scheduling/profile.html", {
        "form": form, "person": request.staff, "company": request.company,
        "charts": charts.staff_charts(
            request.company, request.staff, today
        ),
    })


def _next_shift(person, tz):
    """Il prossimo turno della persona, con orari gia' nel fuso azienda."""
    upcoming = person.shifts.filter(end_at__gte=timezone.now()).select_related(
        "location", "task"
    ).order_by("start_at")[:30]
    shift = next(iter(publishing.visible(person.company, upcoming)), None)
    if shift is None:
        return None
    start, end = shift.start_at.astimezone(tz), shift.end_at.astimezone(tz)
    return {
        "when": f"{dict(WEEKDAYS)[start.weekday()]} {start:%d/%m}",
        "label": f"{start:%H:%M}–{end:%H:%M}",
        "location": shift.location,
        "job_title": shift.job_title,
        "task": shift.task.name if shift.task_id else "",
    }


@staff_required
def me(request):
    """I miei orari: la settimana della persona che ha fatto l'accesso."""
    today = timezone.localdate(timezone=request.company.tz)
    monday = services.parse_week(request.GET.get("week"), today)
    grid = services.week_grid(
        request.company, monday, confirmed_only=True, always=request.staff
    )
    row = next(r for r in grid["rows"] if r["staff"].pk == request.staff.pk)
    sunday = monday + timedelta(days=6)
    has_contract = bool(services.contracts_between(
        request.company, monday, sunday
    ).get(request.staff.pk))
    return render(request, "scheduling/me.html", {
        "person": request.staff,
        "company": request.company,
        "monday": monday,
        "today": today,
        "row": row,
        "cells": [
            dict(cell, name=day["name"])
            for cell, day in zip(row["cells"], grid["days"])
        ],
        "last_day": grid["days"][-1]["date"],
        "has_contract": has_contract,
        "prev_week": monday - timedelta(days=7),
        "next_week": monday + timedelta(days=7),
        "this_week": services.monday_of(today),
        "next_shift": _next_shift(request.staff, request.company.tz),
        "balance": leave.balance(request.staff, today.year),
        "requests": request.staff.time_off_requests.filter(
            end_date__gte=today - timedelta(days=30)
        )[:15],
    })


@staff_required
def my_request_new(request):
    today = timezone.localdate(timezone=request.company.tz)
    initial = {}
    if request.GET.get("kind") in TimeOffRequest.KIND_LABELS:
        initial["kind"] = request.GET["kind"]
    form = TimeOffForm(
        request.POST or None, staff=request.staff, today=today,
        initial=initial,
    )
    if request.method == "POST" and form.is_valid():
        notifications.request_created(form.save())
        messages.success(
            request, "Richiesta inviata: il titolare la vedra' a breve."
        )
        return redirect("scheduling:me")
    return render(request, "scheduling/request_form.html", {
        "form": form,
        "balance": leave.balance(request.staff, today.year),
    })


@staff_required
@require_POST
def my_request_cancel(request, pk):
    item = get_object_or_404(
        TimeOffRequest, pk=pk, staff=request.staff,
        status=TimeOffRequest.PENDING,
    )
    leave.cancel(item, notify_staff=False)
    messages.success(request, "Richiesta annullata.")
    return redirect("scheduling:me")


@planner_required
def requests_list(request):
    status = request.GET.get("status", TimeOffRequest.PENDING)
    items = request.company.time_off_requests.filter(
        staff__in=request.scope_staff
    ).select_related("staff")
    if status in dict(TimeOffRequest.STATUSES):
        items = items.filter(status=status)
    else:
        status = "all"
    items = list(items[:200])
    for item in items:
        item.alerts = (
            leave.warnings(item)
            if item.status == TimeOffRequest.PENDING else []
        )
    return render(request, "scheduling/requests.html", {
        "items": items,
        "status": status,
        "statuses": TimeOffRequest.STATUSES,
        "pending": leave.pending_count(request.company),
    })


@planner_required
@require_POST
def request_decide(request, pk):
    item = get_object_or_404(
        TimeOffRequest, pk=pk, company=request.company,
        staff__in=request.scope_staff,
    )
    action = request.POST.get("action")
    note = request.POST.get("note", "").strip()[:255]
    back = redirect(
        f"{reverse('scheduling:requests')}?status="
        f"{request.POST.get('status', 'pending')}"
    )
    if action == "approve":
        found = leave.approve(item, note)
        if found is None:
            messages.error(request, "La richiesta non e' piu' in attesa.")
        else:
            messages.success(request, f"Approvata: {item}.")
            for text in found:
                messages.warning(request, text)
    elif action == "reject":
        if leave.reject(item, note):
            messages.success(request, f"Rifiutata: {item}.")
        else:
            messages.error(request, "La richiesta non e' piu' in attesa.")
    elif action == "cancel":
        if leave.cancel(item, note):
            messages.success(request, f"Annullata: {item}.")
        else:
            messages.error(request, "La richiesta e' gia' chiusa.")
    else:
        messages.error(request, "Azione non valida.")
    return back


@planner_required
def request_add(request):
    """Il titolare registra un'assenza per conto di un dipendente."""
    initial = {}
    if request.GET.get("kind") in TimeOffRequest.KIND_LABELS:
        initial["kind"] = request.GET["kind"]
    if request.GET.get("staff", "").isdigit():
        initial["staff"] = int(request.GET["staff"])
    today = timezone.localdate(timezone=request.company.tz)
    initial.setdefault("start_date", today)
    form = OwnerTimeOffForm(
        request.POST or None, company=request.company, initial=initial,
        people=request.scope_staff,
    )
    if request.method == "POST" and form.is_valid():
        item = form.save()
        note = request.POST.get("decision_note", "").strip()[:255]
        found = leave.approve(item, note, by_owner_entry=True)
        messages.success(request, f"Registrata e approvata: {item}.")
        for text in found or []:
            messages.warning(request, text)
        return redirect(
            f"{reverse('scheduling:requests')}?status=approved"
        )
    return render(request, "scheduling/request_add.html", {
        "form": form,
        "today": today,
    })


@company_required
def staff_balance(request, pk):
    person = get_object_or_404(StaffMember, pk=pk, company=request.company)
    today = timezone.localdate(timezone=request.company.tz)
    year = today.year
    if request.GET.get("year", "").isdigit():
        year = min(max(int(request.GET["year"]), 2000), 2100)
    saved = LeaveBalance.objects.filter(staff=person, year=year).first()
    form = LeaveBalanceForm(request.POST or None, instance=saved)
    if request.method == "POST" and form.is_valid():
        row = form.save(commit=False)
        row.company, row.staff, row.year = request.company, person, year
        row.save()
        messages.success(request, "Saldi salvati.")
        return redirect(
            f"{reverse('scheduling:staff-balance', args=[person.pk])}"
            f"?year={year}"
        )
    return render(request, "scheduling/balance.html", {
        "person": person,
        "form": form,
        "year": year,
        "balance": leave.balance(person, year),
        "requests": person.time_off_requests.filter(
            start_date__year=year
        ),
    })


@company_required
@require_POST
def balances_renew(request):
    """Copia i totali di ferie e permessi dell'anno scorso su quest'anno."""
    today = timezone.localdate(timezone=request.company.tz)
    count = leave.renew_balances(request.company, today)
    if count:
        people = "1 persona" if count == 1 else f"{count} persone"
        messages.success(
            request,
            f"Totali {today.year - 1} copiati sul {today.year} per {people}. "
            "Controllali da Dipendenti, voce Ferie.",
        )
    else:
        messages.info(request, f"I saldi {today.year} sono gia' impostati.")
    return redirect("smd-dash:dash")


@planner_required
@require_POST
def reassign_done(request, pk):
    item = get_object_or_404(
        ShiftToReassign, pk=pk, company=request.company,
        staff__in=request.scope_staff,
    )
    if item.resolved_at is None:
        item.resolved_at = timezone.now()
        item.save(update_fields=["resolved_at"])
    return redirect(request.POST.get("next") or "smd-dash:dash")


@login_required
def notification_list(request):
    """Le notifiche della persona che ha fatto l'accesso."""
    items = list(Notification.objects.filter(user=request.user)[:100])
    return render(request, "scheduling/notifications.html", {
        "items": items,
        "is_staff_user": hasattr(request.user, "staff_profile"),
    })


@login_required
def notification_go(request, pk):
    """Segna come letta e apre la pagina collegata."""
    item = get_object_or_404(Notification, pk=pk, user=request.user)
    if item.read_at is None:
        item.read_at = timezone.now()
        item.save(update_fields=["read_at"])
    target = item.url
    if not target or not target.startswith("/"):
        target = reverse("scheduling:notifications")
    return redirect(target)


@login_required
@require_POST
def notification_read_all(request):
    Notification.objects.filter(
        user=request.user, read_at__isnull=True
    ).update(read_at=timezone.now())
    return redirect("scheduling:notifications")


@company_required
def task_list(request):
    """Mansioni di ogni sede: elenco e creazione."""
    form = TaskForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Mansione aggiunta.")
        return redirect("scheduling:tasks")
    locations = list(request.company.owner.locations.order_by("name"))
    for location in locations:
        location.task_list = list(location.tasks.all())
    return render(request, "scheduling/tasks.html", {
        "form": form, "locations": locations,
    })


@company_required
def task_edit(request, pk):
    task = get_object_or_404(Task, pk=pk, company=request.company)
    form = TaskForm(
        request.POST or None, instance=task, company=request.company
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Mansione aggiornata.")
        return redirect("scheduling:tasks")
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": f"Modifica mansione: {task.location.name}",
        "back_url": reverse("scheduling:tasks"),
        "delete_url": reverse("scheduling:task-delete", args=[task.pk]),
    })


@company_required
def task_delete(request, pk):
    task = get_object_or_404(Task, pk=pk, company=request.company)
    back = reverse("scheduling:tasks")
    if request.method == "POST":
        task.delete()
        messages.success(request, "Mansione eliminata.")
        return redirect(back)
    return render(request, "scheduling/confirm_delete.html", {
        "title": f"Eliminare la mansione {task.name}?",
        "back_url": back,
        "detail": "I turni che la usano restano, ma senza mansione.",
    })


# --- scambi di turno ------------------------------------------------------

def _swap_rows(items, tz):
    for item in items:
        item.shift_label = swaps.label(item.shift, tz)
        item.other_label = (
            swaps.label(item.colleague_shift, tz)
            if item.colleague_shift_id else ""
        )
    return items


def _swap_queryset(qs):
    return qs.select_related(
        "requester", "colleague", "shift__task", "colleague_shift__task",
        "company",
    )


@staff_required
def my_swaps(request):
    person, tz = request.staff, request.company.tz
    base = _swap_queryset(ShiftSwap.objects.filter(company=request.company))
    incoming = base.filter(
        colleague=person, status=ShiftSwap.WAITING_COLLEAGUE
    )
    sent = base.filter(requester=person)
    history = base.filter(
        Q(requester=person) | Q(colleague=person)
    ).exclude(
        status__in=ShiftSwap.OPEN
    )[:20]
    return render(request, "scheduling/my_swaps.html", {
        "incoming": _swap_rows(list(incoming), tz),
        "sent": _swap_rows(list(sent.filter(status__in=ShiftSwap.OPEN)), tz),
        "history": _swap_rows(list(history), tz),
    })


@staff_required
def my_swap_new(request):
    company, person, tz = request.company, request.staff, request.company.tz
    colleagues = swaps.colleagues(company, person)
    shifts = swaps.future_shifts(person)
    others = publishing.visible(company, WorkShift.objects.filter(
        company=company, staff__in=colleagues,
        start_at__gt=timezone.now(),
    ).select_related("staff", "task", "location").order_by("start_at"))
    initial = {}
    if request.GET.get("shift", "").isdigit():
        initial["shift"] = int(request.GET["shift"])
    form = SwapForm(
        request.POST or None, initial=initial, company=company,
        person=person, shifts=shifts, colleagues=colleagues, others=others,
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            swaps.create(
                company, person, data["colleague"], data["kind"],
                data["shift"], data["colleague_shift"], data["message"],
            )
        except SwapError as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request, "Proposta inviata: ora deve rispondere il collega."
            )
            return redirect("scheduling:my-swaps")
    return render(request, "scheduling/swap_form.html", {
        "form": form,
        "my_shifts": [(s, swaps.label(s, tz)) for s in shifts],
        "colleagues": colleagues,
        "other_shifts": [
            (s, swaps.label(s, tz)) for s in others
            if s.staff_id in {c.pk for c in colleagues}
        ],
    })


def _swap_action(request, pk, action):
    swaps_scope = getattr(request, "scope_staff", None)
    found = ShiftSwap.objects.filter(pk=pk, company=request.company)
    if swaps_scope is not None:
        found = found.filter(requester__in=swaps_scope)
    swap = get_object_or_404(found)
    try:
        action(swap)
    except SwapError as error:
        messages.error(request, str(error))
        return False
    return True


@staff_required
@require_POST
def my_swap_respond(request, pk):
    accept = request.POST.get("action") == "accept"
    if _swap_action(
        request, pk,
        lambda swap: swaps.respond(swap, request.staff, accept),
    ):
        messages.success(
            request,
            "Hai accettato: ora decide il titolare." if accept
            else "Hai rifiutato la proposta.",
        )
    return redirect("scheduling:my-swaps")


@staff_required
@require_POST
def my_swap_cancel(request, pk):
    if _swap_action(
        request, pk, lambda swap: swaps.cancel(swap, request.staff)
    ):
        messages.success(request, "Proposta annullata.")
    return redirect("scheduling:my-swaps")


@planner_required
def swaps_list(request):
    tz = request.company.tz
    base = _swap_queryset(request.company.shift_swaps.filter(
        requester__in=request.scope_staff
    ))
    waiting = _swap_rows(
        list(base.filter(status=ShiftSwap.WAITING_OWNER)), tz
    )
    for item in waiting:
        item.alerts = swaps.warnings(item) + swaps.problems(item)
    return render(request, "scheduling/swaps.html", {
        "waiting": waiting,
        "colleague_waiting": _swap_rows(list(base.filter(
            status=ShiftSwap.WAITING_COLLEAGUE
        )), tz),
        "history": _swap_rows(list(base.exclude(
            status__in=ShiftSwap.OPEN
        )[:30]), tz),
        "pending": leave.pending_count(request.company),
    })


@planner_required
@require_POST
def swap_decide(request, pk):
    note = request.POST.get("note", "").strip()[:255]
    approve = request.POST.get("action") == "approve"

    def run(swap):
        if approve:
            swaps.approve(swap, note)
        else:
            swaps.reject(swap, note)

    if _swap_action(request, pk, run):
        messages.success(
            request,
            "Scambio approvato: i turni sono stati aggiornati." if approve
            else "Scambio rifiutato.",
        )
    return redirect("scheduling:swaps")


@staff_required
def my_team(request):
    """Turni dei colleghi della settimana, in sola lettura.

    Solo se il titolare ha attivato l'opzione. Si mostrano orari, mansione
    e sede: niente ore di contratto, straordinari o motivi delle assenze.
    """
    if not request.company.staff_see_team:
        raise Http404
    today = timezone.localdate(timezone=request.company.tz)
    monday = services.parse_week(request.GET.get("week"), today)
    grid = services.week_grid(request.company, monday, confirmed_only=True)
    rows = []
    for row in grid["rows"]:
        rows.append({
            "name": row["staff"].full_name,
            "mine": row["staff"].pk == request.staff.pk,
            "cells": [
                {
                    "date": cell["date"],
                    "shifts": cell["shifts"],
                    "away": cell["off"] or cell.get("ended"),
                }
                for cell in row["cells"]
            ],
        })
    rows.sort(key=lambda r: (not r["mine"], r["name"].lower()))
    return render(request, "scheduling/team.html", {
        "company": request.company,
        "monday": monday,
        "days": grid["days"],
        "today": today,
        "rows": rows,
        "prev_week": monday - timedelta(days=7),
        "next_week": monday + timedelta(days=7),
        "this_week": services.monday_of(today),
    })


@company_required
def plan_page(request):
    """Il piano dell'azienda: limiti, uso, prova e confronto dei piani."""
    company = request.company
    active_plan = plans.effective(company)
    staff_used = company.staff.filter(is_active=True).count()
    locations_used = company.owner.locations.count()
    rows = []
    for key, data in plans.PLANS.items():
        rows.append({
            "key": key, **data,
            "current": key == active_plan,
            "includes_clock_in": data["clock_in"],
        })
    return render(request, "scheduling/plan.html", {
        "profile_gaps": plans.profile_gaps(request.user),
        "company": company,
        "plan": plans.PLANS[active_plan],
        "plan_key": active_plan,
        "days_left": plans.days_left(company),
        "staff_used": staff_used,
        "staff_max": plans.limit(company, "max_staff"),
        "locations_used": locations_used,
        "locations_max": plans.limit(company, "max_locations"),
        "over_staff": plans.limit(company, "max_staff") is not None
        and staff_used > plans.limit(company, "max_staff"),
        "over_locations": plans.limit(company, "max_locations") is not None
        and locations_used > plans.limit(company, "max_locations"),
        "clock_in": plans.allows(company, "clock_in"),
        "clock_in_extra": company.clock_in_extra,
        "trial_available": plans.trial_available(company),
        "trial_days": plans.TRIAL_DAYS,
        "trial_plan": plans.PLANS[plans.TRIAL_PLAN]["label"],
        "clock_in_price": plans.CLOCK_IN_PRICE,
        "plans": rows,
    })


@company_required
@require_POST
def plan_trial(request):
    gaps = plans.profile_gaps(request.user)
    if gaps and plans.trial_available(request.company):
        messages.error(
            request,
            "Per avviare la prova completa prima il profilo: manca "
            + " e ".join(gaps) + ".",
        )
        return redirect("scheduling:plan")
    if plans.start_trial(request.company):
        messages.success(
            request,
            "Prova attiva: hai il piano "
            f"{plans.PLANS[plans.TRIAL_PLAN]['label']} "
            f"per {plans.TRIAL_DAYS} giorni.",
        )
    else:
        messages.error(
            request, "La prova non e' disponibile per la tua azienda."
        )
    return redirect("scheduling:plan")


@company_required
def company_settings(request):
    """Impostazioni del titolare: visibilita', email, soglie statistiche."""
    from .forms import CompanySettingsForm

    form = CompanySettingsForm(request.POST or None, instance=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Impostazioni salvate.")
        return redirect("scheduling:settings")
    return render(request, "scheduling/settings.html", {
        "form": form, "company": request.company,
        "clock_in_allowed": plans.allows(request.company, "clock_in"),
        "clock_in_active": plans.clock_in_active(request.company),
        "clock_in_price": plans.CLOCK_IN_PRICE,
    })


@company_required
def clock_in(request):
    """Timbrature: per ora solo la pagina del modulo (ossatura)."""
    if not plans.clock_in_active(request.company):
        messages.info(
            request, "Le timbrature sono spente: puoi attivarle dalle "
                     "impostazioni, se il tuo piano le prevede.")
        return redirect("scheduling:settings")
    return render(request, "scheduling/clock_in.html", {
        "company": request.company,
    })
