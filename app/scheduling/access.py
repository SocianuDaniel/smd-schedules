"""Invito dei dipendenti: crea l'utente e manda il link per la password."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.contrib.sites.shortcuts import get_current_site
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from app import tasks

from . import services


class InviteError(Exception):
    """Motivo per cui l'invito non e' possibile (testo per il titolare)."""


def has_access(person):
    """True se la persona ha gia' scelto la password."""
    return bool(person.user_id and person.user.has_usable_password())


def invite(request, person):
    """Crea (o recupera) l'utente della persona e spedisce l'invito."""
    email = (person.email or "").strip()
    if not email:
        raise InviteError(f"{person}: manca l'email, aggiungila e riprova.")
    if not person.is_active:
        raise InviteError(f"{person} non e' attivo.")
    if has_access(person):
        raise InviteError(f"{person} ha gia' accesso.")
    today = timezone.localdate(timezone=person.company.tz)
    if not services.has_contract_from(person, today):
        raise InviteError(
            f"{person}: crea prima il contratto, poi invia l'invito."
        )

    users = get_user_model().objects
    if person.user_id is None:
        if users.filter(email__iexact=email).exists():
            raise InviteError(
                f"L'email {email} e' gia' registrata con un altro account."
            )
        person.user = users.create_user(
            email=email,
            first_name=person.first_name,
            last_name=person.last_name,
            is_active=True,
        )
    user = person.user
    if user.email.lower() != email.lower():
        raise InviteError(
            "L'email e' cambiata dopo il primo invito: "
            "non posso reinviarlo a un indirizzo diverso."
        )

    person.invited_at = timezone.now()
    person.save(update_fields=["user", "invited_at"])
    _send(request, person, user)
    return user


def _send(request, person, user):
    site = get_current_site(request)
    link = "{}://{}{}".format(
        "https" if request.is_secure() else "http",
        request.get_host() or site.domain,
        reverse("smd-dash:user-password-reset-confirm", kwargs={
            "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": default_token_generator.make_token(user),
        }),
    )
    message = render_to_string("scheduling/email/invite.html", {
        "person": person,
        "company": person.company,
        "link": link,
        "site_url": link.split("/", 3)[0] + "//" + link.split("/", 3)[2] + "/",
    })
    tasks.send_html_email.delay(
        f"{person.company.name}: accesso ai tuoi orari",
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
    )
