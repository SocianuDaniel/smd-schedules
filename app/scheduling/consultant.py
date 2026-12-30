"""Consulente del lavoro: invito e estrazione delle ore del mese."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from app import tasks

from . import services
from .models import ConsultantAccess, StaffMember


class ConsultantError(Exception):
    """Motivo per cui l'invito non e' possibile (testo per il titolare)."""


def _base(request):
    return "{}://{}".format(
        "https" if request.is_secure() else "http", request.get_host())


def invite(request, company, email):
    """Abilita un consulente: crea l'utente se serve e gli scrive."""
    email = (email or "").strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise ConsultantError("Indirizzo email non valido.")
    users = get_user_model().objects
    user = users.filter(email__iexact=email).first()
    if user is not None:
        if user.pk == company.owner.user_id:
            raise ConsultantError("Questo e' il tuo indirizzo.")
        if StaffMember.objects.filter(company=company, user=user).exists():
            raise ConsultantError(
                "Questo indirizzo e' di un tuo dipendente: usa quello del "
                "consulente."
            )
        if ConsultantAccess.objects.filter(
                company=company, user=user).exists():
            raise ConsultantError("Questo consulente e' gia' abilitato.")
    new_account = user is None
    if new_account:
        user = users.create_user(email=email, is_active=True)
    ConsultantAccess.objects.create(company=company, user=user)
    if new_account or not user.has_usable_password():
        link = _base(request) + reverse(
            "smd-dash:user-password-reset-confirm", kwargs={
                "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
                "token": default_token_generator.make_token(user),
            })
        first_access = True
    else:
        link = _base(request) + reverse("smd-dash:user-login")
        first_access = False
    html = render_to_string("scheduling/email/consultant_invite.html", {
        "company": company, "link": link, "first_access": first_access,
        "site_url": _base(request) + "/",
    })
    tasks.send_html_email.delay(
        f"{company.name}: accesso come consulente del lavoro", html,
        settings.DEFAULT_FROM_EMAIL, [user.email],
    )
    return user


def companies_for(user):
    """Aziende che hanno abilitato questo consulente (e il cui piano lo
    prevede)."""
    from . import plans

    accesses = ConsultantAccess.objects.filter(user=user).select_related(
        "company", "company__owner")
    return [
        item.company for item in accesses
        if plans.allows(item.company, "consultant")
    ]


def parse_month(value, today):
    """'2030-03' -> (2030, 3); se manca o e' sbagliato, il mese corrente."""
    try:
        year, month = (int(part) for part in str(value).split("-"))
        date(year, month, 1)
        return year, month
    except (TypeError, ValueError):
        return today.year, today.month


def month_report(company, year, month):
    """Ore del mese per persona, solo dei giorni confermati.

    Ritorna {"first","last","rows","days"}. Lo straordinario e' settimanale:
    una settimana a cavallo di due mesi conta nel mese in cui finisce.
    """
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    people = {}
    detail = []
    monday = services.monday_of(first)
    while monday <= last:
        grid = services.week_grid(company, monday, confirmed_only=True)
        week_end = monday + timedelta(days=6)
        for row in grid["rows"]:
            item = people.setdefault(row["staff"].pk, {
                "staff": row["staff"], "name": row["staff"].full_name,
                "worked": Decimal(0), "absence": Decimal(0),
                "overtime": Decimal(0), "days": 0,
            })
            if first <= week_end <= last:
                item["overtime"] += row["overtime"]
            for cell in row["cells"]:
                if not first <= cell["date"] <= last:
                    continue
                worked = sum((s["hours"] for s in cell["shifts"]), Decimal(0))
                credit = cell["credit"] or Decimal(0)
                if not (worked or credit):
                    continue
                item["worked"] += worked
                item["absence"] += credit
                item["days"] += 1 if worked else 0
                detail.append({
                    "name": item["name"], "date": cell["date"],
                    "worked": worked, "absence": credit,
                    "absence_label": cell["credit_label"] if credit else "",
                    "rest": cell["rest"],
                })
        monday += timedelta(days=7)
    rows = sorted(people.values(), key=lambda r: r["name"].lower())
    for item in rows:
        item["total"] = item["worked"] + item["absence"]
    detail.sort(key=lambda r: (r["name"].lower(), r["date"]))
    return {"first": first, "last": last, "rows": rows, "days": detail}


def _num(value):
    return f"{value:.1f}".replace(".", ",")


def to_csv(report, kind):
    """CSV pronto per Excel italiano: punto e virgola, virgola decimale."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    if kind == "detail":
        writer.writerow([
            "Dipendente", "Data", "Ore lavorate", "Tipo di assenza",
            "Ore di assenza", "Giorno di riposo",
        ])
        for day in report["days"]:
            writer.writerow([
                day["name"], f"{day['date']:%d/%m/%Y}", _num(day["worked"]),
                day["absence_label"], _num(day["absence"]),
                "si" if day["rest"] else "",
            ])
    else:
        writer.writerow([
            "Dipendente", "Giorni lavorati", "Ore lavorate",
            "Ore di assenza", "Totale ore", "Ore di straordinario",
        ])
        for row in report["rows"]:
            writer.writerow([
                row["name"], row["days"], _num(row["worked"]),
                _num(row["absence"]), _num(row["total"]),
                _num(row["overtime"]),
            ])
    return "\ufeff" + out.getvalue()
