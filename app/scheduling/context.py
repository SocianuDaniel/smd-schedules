from .models import Company, Notification, TimeOffRequest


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
    return found
