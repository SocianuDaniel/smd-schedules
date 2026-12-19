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
