"""
Piani e limiti.

Tutti i piani usano gli stessi modelli: cambia solo cio' che si puo'
creare o vedere. Passare a un piano superiore non richiede migrazioni.
I numeri sono valori di esempio, da decidere in base al mercato.
"""

DEFAULT_PLAN = "free"

PLANS = {
    "free": {
        "label": "Gratuito",
        "max_locations": 1,
        "max_staff": 10,
        "max_templates": 3,
        "org_units": False,
    },
    "pro": {
        "label": "Pro",
        "max_locations": 10,
        "max_staff": 100,
        "max_templates": 20,
        "org_units": False,
    },
    "business": {
        "label": "Business",
        "max_locations": None,  # nessun limite
        "max_staff": None,
        "max_templates": None,
        "org_units": True,
    },
}


def limit(company, key):
    """Valore del limite `key` per il piano dell'azienda."""
    plan = PLANS.get(company.plan, PLANS[DEFAULT_PLAN])
    return plan[key]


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
