"""Content-Security-Policy con nonce: gli script nelle pagine girano solo se
portano il nonce di quella richiesta, quindi un testo iniettato non parte."""
import secrets

from django.conf import settings

POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'nonce-{nonce}' https://cdn.jsdelivr.net "
    "https://kit.fontawesome.com https://www.google.com/recaptcha/ "
    "https://www.gstatic.com/recaptcha/; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net "
    "https://fonts.googleapis.com https://ka-f.fontawesome.com; "
    "font-src 'self' data: https://fonts.gstatic.com "
    "https://ka-f.fontawesome.com https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://www.gstatic.com https://www.google.com; "
    "connect-src 'self' https://ka-f.fontawesome.com "
    "https://www.google.com; "
    "frame-src https://www.google.com/recaptcha/ "
    "https://recaptcha.google.com/recaptcha/; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'self'"
)


class CSPMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        # CSP_REPORT_ONLY=1: la policy non blocca, segnala soltanto
        # (errori nella console del browser).
        name = (
            "Content-Security-Policy-Report-Only"
            if getattr(settings, "CSP_REPORT_ONLY", False)
            else "Content-Security-Policy"
        )
        response.setdefault(name, POLICY.format(nonce=request.csp_nonce))
        return response
