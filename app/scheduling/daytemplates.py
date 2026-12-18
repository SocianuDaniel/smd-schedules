"""Template di giorno: turni senza persona, ricavati da un giorno salvato.

Un template nasce dai turni gia' salvati di un giorno in una sede: si
toglie la persona e restano orari, pausa e mansione.
"""
from django.db import transaction

from . import plans, services
from .models import DayTemplate, TemplateSlot, WorkShift

MAX_SLOTS = 40


class TemplateError(Exception):
    """Errore da mostrare all'utente. `status` e' il codice HTTP."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def as_data(template):
    """Template in formato per la pagina: ore dalla mezzanotte del giorno."""
    return {
        "id": template.pk,
        "name": template.name,
        "slots": [
            {
                "start": slot.start_minute / 60,
                "duration": slot.duration_minutes / 60,
                "break_minutes": slot.break_minutes,
                "job_title": slot.job_title,
                "task": slot.task_id,
            }
            for slot in template.slots.all()
        ],
    }


def template_list(company):
    templates = company.day_templates.prefetch_related("slots")
    return [as_data(template) for template in templates]


def save_from_day(company, name, day, location, replace=False):
    name = (name or "").strip() if isinstance(name, str) else ""
    if not name:
        raise TemplateError("Scrivi un nome per il template.")
    if len(name) > 60:
        raise TemplateError("Il nome puo' avere al massimo 60 caratteri.")

    tz = company.tz
    start, end = services.day_bounds(day, tz)
    shifts = list(
        WorkShift.objects.filter(
            company=company,
            location=location,
            start_at__gte=start,
            start_at__lt=end,
            staff__is_active=True,
        ).order_by("start_at", "id")
    )
    if not shifts:
        raise TemplateError(
            "Non ci sono turni salvati in questo giorno: salva la "
            "pianificazione e riprova."
        )
    if len(shifts) > MAX_SLOTS:
        raise TemplateError(
            f"Troppi turni per un template (al massimo {MAX_SLOTS})."
        )

    midnight = start.astimezone(tz).replace(
        hour=0, minute=0, second=0, microsecond=0, tzinfo=None
    )
    slots = []
    for shift in shifts:
        # Orologio locale: un turno 22:00-02:00 resta 22:00-02:00 anche
        # nei giorni con il cambio d'ora.
        first = shift.start_at.astimezone(tz).replace(tzinfo=None)
        last = shift.end_at.astimezone(tz).replace(tzinfo=None)
        begin = round((first - midnight).total_seconds() / 60)
        length = round((last - first).total_seconds() / 60)
        slots.append(TemplateSlot(
            start_minute=begin,
            duration_minutes=length,
            break_minutes=min(shift.break_minutes, max(length - 1, 0)),
            job_title=shift.job_title,
            task_id=shift.task_id,
        ))

    with transaction.atomic():
        existing = company.day_templates.select_for_update().filter(
            name__iexact=name
        ).first()
        if existing and not replace:
            raise TemplateError(
                f"Esiste gia' un template chiamato «{existing.name}».",
                status=409,
            )
        if existing:
            existing.slots.all().delete()
            template = existing
            template.name = name
            template.save(update_fields=["name"])
        else:
            if not plans.can_add_template(company):
                raise TemplateError(
                    "Hai raggiunto il numero massimo di template del tuo "
                    "piano. Elimina un template o passa a un piano superiore."
                )
            template = DayTemplate.objects.create(company=company, name=name)
        for slot in slots:
            slot.template = template
        TemplateSlot.objects.bulk_create(slots)
    return template_list(company)


def delete(company, template_id):
    deleted, _ = company.day_templates.filter(pk=template_id).delete()
    if not deleted:
        raise TemplateError("Template non trovato.", status=404)
    return template_list(company)
