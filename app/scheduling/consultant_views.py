"""Pagine del consulente del lavoro e del titolare che lo abilita."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import consultant, plans
from .models import ConsultantAccess
from .views import company_required


def consultant_required(view):
    """Login e almeno un'azienda che ha abilitato questo consulente."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not ConsultantAccess.objects.filter(user=request.user).exists():
            messages.error(request, "Questo account non e' un consulente.")
            return redirect("home:home")
        request.consultant_companies = consultant.companies_for(request.user)
        return view(request, *args, **kwargs)
    return wrapper


@company_required
def manage(request):
    """Il titolare invita e revoca i consulenti."""
    company = request.company
    allowed = plans.allows(company, "consultant")
    email = ""
    if request.method == "POST":
        email = request.POST.get("email", "")
        if not allowed:
            messages.error(
                request, "L'accesso del consulente e' nei piani Pro e "
                         "Business.")
        else:
            try:
                user = consultant.invite(request, company, email)
            except consultant.ConsultantError as error:
                messages.error(request, str(error))
            else:
                messages.success(
                    request, f"Invito inviato a {user.email}.")
                return redirect("scheduling:consultant")
    return render(request, "scheduling/consultant_manage.html", {
        "company": company, "allowed": allowed, "email": email,
        "accesses": company.consultant_accesses.select_related("user"),
    })


@company_required
@require_POST
def revoke(request, pk):
    access = request.company.consultant_accesses.filter(pk=pk).first()
    if access is None:
        raise Http404
    email = access.user.email
    access.delete()
    messages.success(request, f"Accesso di {email} revocato.")
    return redirect("scheduling:consultant")


@consultant_required
def home(request):
    return render(request, "scheduling/consultant_home.html", {
        "companies": request.consultant_companies,
    })


@consultant_required
def hours(request, company_id):
    company = next(
        (c for c in request.consultant_companies if c.pk == company_id),
        None,
    )
    if company is None:
        raise Http404
    today = timezone.localdate(timezone=company.tz)
    year, month = consultant.parse_month(request.GET.get("month"), today)
    report = consultant.month_report(company, year, month)
    kind = request.GET.get("csv")
    if kind in ("summary", "detail"):
        response = HttpResponse(
            consultant.to_csv(report, kind),
            content_type="text/csv; charset=utf-8",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="ore-{year}-{month:02d}-{kind}.csv"'
        )
        return response
    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    return render(request, "scheduling/consultant_hours.html", {
        "company": company, "report": report,
        "month": f"{year}-{month:02d}",
        "prev_month": f"{prev_year}-{prev_month:02d}",
        "next_month": f"{next_year}-{next_month:02d}",
    })
