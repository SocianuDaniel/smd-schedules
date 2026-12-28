"""Scelta sui cookie: il banner e i servizi esterni la leggono da qui."""

COOKIE_NAME = "smd_cookie_consent"
ESSENTIAL = "essential"
ALL = "all"


def cookie_consent(request):
    value = request.COOKIES.get(COOKIE_NAME)
    return {
        "cookie_answered": value in (ESSENTIAL, ALL),
        "cookie_external": value == ALL,
        "cookie_name": COOKIE_NAME,
    }


def csp(request):
    return {"csp_nonce": getattr(request, "csp_nonce", "")}


def seo(request):
    """Indirizzo ufficiale della pagina (per canonical e anteprime)."""
    from django.conf import settings
    base = (settings.SITE_URL or "").rstrip("/")
    return {"site_base": base, "canonical_url": base + request.path}
