from .models import Notification


def notifications(request):
    """Numero di avvisi non letti, per la campanella nel menu."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"unread_notifications": Notification.objects.filter(
        user=user, read_at__isnull=True
    ).count()}
