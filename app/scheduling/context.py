from datetime import timedelta

from . import plans, services
from .models import (
    Company, Notification, ShiftSwap, StaffMember, TimeOffRequest,
)


def notifications(request):
    """Contatori del menu: avvisi non letti e, per il titolare, richieste
    in attesa."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    found = {"unread_notifications": Notification.objects.filter(
        user=user, read_at__isnull=True
    ).count()}
    company = Company.objects.filter(owner__user=user).first()
    # Chi ha solo accessi da consulente (nessuna azienda, nessun posto da
    # dipendente) vede il menu del consulente.
    if (company is None and not hasattr(user, "staff_profile")
            and user.consultant_accesses.exists()):
        found["is_consultant"] = True
    if company is not None:
        found["clock_in_active"] = plans.clock_in_active(company)
        if company.deletion_requested_at is not None:
            found["deletion_date"] = (
                company.deletion_requested_at + timedelta(days=7)
            )
        found["pending_requests"] = TimeOffRequest.objects.filter(
            company=company, status=TimeOffRequest.PENDING
        ).count()
        found["pending_swaps"] = ShiftSwap.objects.filter(
            company=company, status=ShiftSwap.WAITING_OWNER
        ).count()
    person = StaffMember.objects.filter(
        user=user, is_active=True
    ).select_related("company").first()
    if person is not None:
        found["incoming_swaps"] = ShiftSwap.objects.filter(
            colleague=person, status=ShiftSwap.WAITING_COLLEAGUE
        ).count()
        places = list(person.manages.all())
        if places and plans.allows(person.company, "managers"):
            # Preposto: richieste e scambi in attesa delle sue sedi.
            mine = services.staff_in_locations(person.company, places)
            found["is_manager"] = True
            found["pending_requests"] = TimeOffRequest.objects.filter(
                company=person.company, status=TimeOffRequest.PENDING,
                staff__in=mine,
            ).count()
            found["pending_swaps"] = ShiftSwap.objects.filter(
                company=person.company, status=ShiftSwap.WAITING_OWNER,
                requester__in=mine,
            ).count()
    return found
