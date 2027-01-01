"""
Piani e limiti.

Tutti i piani usano gli stessi modelli: cambia solo cio' che si puo'
creare o vedere. Passare a un piano superiore non richiede migrazioni.
I prezzi sono per azienda (non per sede), IVA esclusa, e sono ancora da
verificare sul mercato.

Il piano in vigore e' quello scelto, a meno che sia a tempo e scaduto: da
quel giorno si torna al gratuito. Nulla viene cancellato: chi supera i
limiti non puo' aggiungere altro finche' non rientra.
"""
from datetime import timedelta

from django.utils import timezone

DEFAULT_PLAN = "free"
TRIAL_PLAN = "pro"
TRIAL_DAYS = 30
CLOCK_IN_PRICE = 9  # euro al mese, per azienda

PLANS = {
    "free": {
        "label": "Gratuito",
        "price_month": 0,
        "price_year": 0,
        "max_locations": 1,
        "max_staff": 10,
        "max_templates": 3,
        "org_units": False,
        "clock_in": False,
        "managers": False,
        "consultant": False,
    },
    "pro": {
        "label": "Pro",
        "price_month": 19,
        "price_year": 190,
        "max_locations": 3,
        "max_staff": 30,
        "max_templates": 20,
        "org_units": False,
        "clock_in": True,
        "managers": True,
        "consultant": True,
    },
    "business": {
        "label": "Business",
        "price_month": 49,
        "price_year": 490,
        "max_locations": 10,
        "max_staff": 100,
        "max_templates": None,  # nessun limite
        "org_units": True,
        "clock_in": True,
        "managers": True,
        "consultant": True,
    },
}


def today_for(company):
    return timezone.now().astimezone(company.tz).date()


def effective(company, today=None):
    """Chiave del piano in vigore oggi (il gratuito se quello a tempo e'
    scaduto)."""
    key = company.plan if company.plan in PLANS else DEFAULT_PLAN
    if key != DEFAULT_PLAN and company.plan_until:
        if company.plan_until < (today or today_for(company)):
            return DEFAULT_PLAN
    return key


def label(company):
    return PLANS[effective(company)]["label"]


def limit(company, key):
    """Valore del limite `key` per il piano in vigore."""
    return PLANS[effective(company)][key]


def allows(company, feature):
    """Funzione inclusa nel piano o acquistata a parte (timbrature)."""
    if feature == "clock_in" and company.clock_in_extra:
        return True
    return bool(PLANS[effective(company)][feature])


def clock_in_active(company):
    """Timbrature in uso: il titolare le ha accese e il piano (o l'extra)
    le prevede. Se il piano scade l'interruttore resta, ma non vale."""
    return bool(company.clock_in_enabled and allows(company, "clock_in"))


def days_left(company, today=None):
    """Giorni che restano al piano a tempo (None se non ha scadenza)."""
    if effective(company, today) == DEFAULT_PLAN or not company.plan_until:
        return None
    return (company.plan_until - (today or today_for(company))).days


def trial_available(company):
    return (
        company.plan == DEFAULT_PLAN and not company.trial_used
        and effective(company) == DEFAULT_PLAN
    )


def profile_gaps(user):
    """Cosa manca nel profilo per poter provare Pro (lista di testi)."""
    gaps = []
    if not (
        user.company_name.strip()
        or (user.first_name.strip() and user.last_name.strip())
    ):
        gaps.append("ragione sociale oppure nome e cognome")
    if not (user.mobile_phone and str(user.mobile_phone).strip()):
        gaps.append("numero di telefono")
    return gaps


def start_trial(company, today=None):
    """Prova di Pro per 30 giorni, una sola volta. True se e' partita."""
    if not trial_available(company):
        return False
    today = today or today_for(company)
    company.plan = TRIAL_PLAN
    company.plan_until = today + timedelta(days=TRIAL_DAYS)
    company.trial_used = True
    company.plan_warned = 0
    company.save(update_fields=[
        "plan", "plan_until", "trial_used", "plan_warned",
    ])
    return True


def _until_text(company):
    return f"{company.plan_until:%d/%m/%Y}"


def check_expiry(company, today=None):
    """Avvisi al titolare (7 giorni prima, 1 giorno prima e alla fine) e
    ritorno al gratuito. Si chiama quando il titolare usa il sito."""
    if company.plan == DEFAULT_PLAN or not company.plan_until:
        return
    from django.urls import reverse

    from . import notifications
    from .models import Notification

    today = today or today_for(company)
    left = (company.plan_until - today).days
    name = PLANS.get(company.plan, PLANS[DEFAULT_PLAN])["label"]
    free = PLANS[DEFAULT_PLAN]
    url = reverse("scheduling:plan")
    if left < 0:
        if company.plan_warned != 99:
            company.plan = DEFAULT_PLAN
            company.plan_until = None
            company.trial_used = True
            company.plan_warned = 99
            company.save(update_fields=[
                "plan", "plan_until", "trial_used", "plan_warned",
            ])
            notifications.notify(
                notifications.owner_user(company), company,
                Notification.DECISION,
                f"Il piano {name} e' terminato",
                f"Sei tornato al piano Gratuito. Dipendenti e sedi restano "
                f"dove sono, ma non puoi aggiungerne oltre i limiti "
                f"({free['max_staff']} dipendenti, {free['max_locations']} "
                f"sede).", url,
            )
        return
    step = 1 if left <= 1 else 7 if left <= 7 else 0
    if step and (company.plan_warned == 0 or company.plan_warned > step):
        company.plan_warned = step
        company.save(update_fields=["plan_warned"])
        when = "domani" if left <= 1 else f"tra {left} giorni"
        notifications.notify(
            notifications.owner_user(company), company,
            Notification.DECISION,
            f"Il piano {name} scade {when}",
            f"Fino al {_until_text(company)} hai il piano {name}. Poi "
            f"torni al Gratuito: dati al sicuro, ma limiti di "
            f"{free['max_staff']} dipendenti e {free['max_locations']} "
            f"sede per aggiungere altro.", url,
        )


def can_add_location(company):
    max_locations = limit(company, "max_locations")
    return (
        max_locations is None
        or company.owner.locations.count() < max_locations
    )


def can_add_staff(company):
    max_staff = limit(company, "max_staff")
    return (
        max_staff is None
        or company.staff.filter(is_active=True).count() < max_staff
    )


def can_add_template(company):
    max_templates = limit(company, "max_templates")
    return (
        max_templates is None
        or company.day_templates.count() < max_templates
    )
