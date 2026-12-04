from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import plans, services
from .forms import ShiftForm, StaffForm
from .models import StaffMember, WorkShift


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
        return view(request, *args, **kwargs)
    return wrapper


def _week_url(day):
    monday = services.monday_of(day)
    return f"{reverse('scheduling:week')}?week={monday.isoformat()}"


@company_required
def week(request):
    monday = services.parse_week(request.GET.get("week"))
    grid = services.week_grid(request.company, monday)
    context = {
        "company": request.company,
        "monday": monday,
        "sunday": monday + timedelta(days=6),
        "grid": grid,
        "prev_url": _week_url(monday - timedelta(days=7)),
        "next_url": _week_url(monday + timedelta(days=7)),
        "today_url": _week_url(date.today()),
        "has_staff": request.company.staff.filter(is_active=True).exists(),
    }
    return render(request, "scheduling/week.html", context)


def _initial_from_query(request):
    initial = {}
    if request.GET.get("date"):
        initial["date"] = request.GET["date"]
    if request.GET.get("staff", "").isdigit():
        initial["staff"] = int(request.GET["staff"])
    return initial


@company_required
def shift_create(request):
    form = ShiftForm(
        request.POST or None,
        company=request.company,
        initial=_initial_from_query(request),
    )
    if request.method == "POST" and form.is_valid():
        shift = form.save()
        messages.success(request, "Turno salvato.")
        return redirect(_week_url(shift.start_at.astimezone(
            request.company.tz).date()))
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": "Nuovo turno",
        "back_url": reverse("scheduling:week"),
    })


@company_required
def shift_edit(request, pk):
    shift = get_object_or_404(WorkShift, pk=pk, company=request.company)
    form = ShiftForm(
        request.POST or None, company=request.company, instance=shift
    )
    if request.method == "POST" and form.is_valid():
        shift = form.save()
        messages.success(request, "Turno aggiornato.")
        return redirect(_week_url(shift.start_at.astimezone(
            request.company.tz).date()))
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": "Modifica turno",
        "back_url": reverse("scheduling:week"),
        "delete_url": reverse("scheduling:shift-delete", args=[shift.pk]),
    })


@company_required
def shift_delete(request, pk):
    shift = get_object_or_404(WorkShift, pk=pk, company=request.company)
    start = shift.start_at.astimezone(request.company.tz)
    back = _week_url(start.date())
    if request.method == "POST":
        shift.delete()
        messages.success(request, "Turno eliminato.")
        return redirect(back)
    return render(request, "scheduling/confirm_delete.html", {
        "title": "Eliminare questo turno?",
        "detail": f"{shift.staff}, {start:%d/%m/%Y %H:%M}",
        "back_url": back,
    })


@company_required
@require_POST
def copy_week(request):
    monday = services.parse_week(request.POST.get("week"))
    copied, skipped = services.copy_week(request.company, monday)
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
            "con turni gia' presenti.",
        )
    return redirect(_week_url(monday + timedelta(days=7)))


@company_required
def staff_list(request):
    company = request.company
    staff = list(company.staff.all())
    return render(request, "scheduling/staff_list.html", {
        "staff": staff,
        "active_count": sum(1 for person in staff if person.is_active),
        "max_staff": plans.limit(company, "max_staff"),
        "plan_label": plans.PLANS[company.plan]["label"],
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
def staff_edit(request, pk):
    person = get_object_or_404(StaffMember, pk=pk, company=request.company)
    form = StaffForm(
        request.POST or None, instance=person, company=request.company
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dipendente aggiornato.")
        return redirect("scheduling:staff-list")
    return render(request, "scheduling/form.html", {
        "form": form,
        "title": f"Modifica {person}",
        "back_url": reverse("scheduling:staff-list"),
    })
