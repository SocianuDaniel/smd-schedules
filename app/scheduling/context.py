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
    if company is not None:
        found["pending_requests"] = TimeOffRequest.objects.filter(
            company=company, status=TimeOffRequest.PENDING
        ).count()
        found["pending_swaps"] = ShiftSwap.objects.filter(
            company=company, status=ShiftSwap.WAITING_OWNER
        ).count()
    person = StaffMember.objects.filter(user=user, is_active=True).first()
    if person is not None:
        found["incoming_swaps"] = ShiftSwap.objects.filter(
            colleague=person, status=ShiftSwap.WAITING_COLLEAGUE
        ).count()
    return found
