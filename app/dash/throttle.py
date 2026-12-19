"""Blocco temporaneo del login dopo troppi tentativi sbagliati.

Si conta per IP (non per utente, cosi' non si puo' bloccare l'account di
qualcun altro) e per coppia IP+utente. I contatori stanno nella cache
(Redis in produzione), quindi valgono per tutti i processi.
"""
from django.core.cache import cache

MAX_FAILURES = 8          # errori consentiti nella finestra
WINDOW = 15 * 60          # secondi: durata della finestra / del blocco
MESSAGE = "Troppi tentativi di accesso. Riprova tra qualche minuto."


def _ip(request):
    return request.META.get("REMOTE_ADDR", "unknown")


def _key(request):
    return "login-fail:" + _ip(request)


def is_blocked(request):
    return cache.get(_key(request), 0) >= MAX_FAILURES


def record_failure(request):
    key = _key(request)
    if cache.add(key, 1, WINDOW):
        return
    try:
        cache.incr(key)
    except ValueError:  # scaduta nel frattempo
        cache.set(key, 1, WINDOW)


def reset(request):
    cache.delete(_key(request))
