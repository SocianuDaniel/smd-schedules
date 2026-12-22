from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.template.loader import render_to_string

from app import tasks
from .forms import ContactForm

# Create your views here.
from core import models


FEATURES = [
    ("🗓️", "Griglia settimanale", "Tutti i turni della settimana in una vista, con ore totali e straordinari per persona."),
    ("⏱️", "Planner giornaliero", "Trascina i turni su una linea del tempo, aggiungi o sposta persone e vedi subito i conflitti."),
    ("📄", "Contratti e straordinari", "Ore settimanali, giorni di riposo e variazioni di contratto: il calcolo è automatico."),
    ("🏖️", "Ferie e permessi", "I dipendenti inviano le richieste, tu approvi: i turni interessati si liberano da soli."),
    ("🔔", "Notifiche ed email", "Ogni cambio di orario o decisione arriva a chi di competenza, nell'app e via email."),
    ("📱", "Funziona su telefono", "Ogni dipendente ha il suo accesso e vede subito il prossimo turno e i saldi di ferie."),
]


def home(request):
    return render(request, "home/index.html", {"features": FEATURES})
def cookies(request):
    """Informativa sui cookie e scelta del consenso."""
    return render(request, "home/cookies.html")


def load_provincie(request):
    regione_id = request.GET.get("regione")
    provincie = models.Provincia.objects.filter(regione_id=regione_id).order_by("nome")
    return render(request, 'home/opzioni_provincie.html',{'provincie':provincie})
def load_comune(request):
    provincia_id = request.GET.get('provincia')
    comuni = models.Comune.objects.filter(provincia_id=provincia_id).order_by('denominazione')
    return render(request,'home/opzioni_comuni.html', {'comuni':comuni})

def load_cap(request):
    comune_id = request.GET.get('comune')
    caps = models.ComuneCap.objects.filter(comune_id=comune_id).order_by('cap')
    return render(request,'home/opzioni_caps.html', {'caps':caps})


CONTACT_LIMIT = 5          # richieste per IP...
CONTACT_WINDOW = 60 * 60   # ...ogni ora


def _contact_key(request):
    return "contact:" + request.META.get("REMOTE_ADDR", "unknown")


def demo(request):
    """Guida illustrata all'uso del sito e modulo di richiesta informazioni."""
    form = ContactForm(request.POST or None)
    if request.method == "POST":
        key = _contact_key(request)
        if cache.get(key, 0) >= CONTACT_LIMIT:
            form.add_error(None, "Hai inviato troppe richieste: riprova più tardi.")
        elif form.is_valid():
            data = form.cleaned_data
            body = render_to_string("home/email/contact.html", {
                "name": data["name"], "email": data["email"],
                "company": data["company"], "text": data["message"],
                "site_url": settings.SITE_URL,
            })
            tasks.send_html_email.delay(
                "Richiesta informazioni da %s" % data["name"][:60],
                body, settings.DEFAULT_FROM_EMAIL,
                [settings.CONTACT_EMAIL], [data["email"]],
            )
            if not cache.add(key, 1, CONTACT_WINDOW):
                try:
                    cache.incr(key)
                except ValueError:
                    cache.set(key, 1, CONTACT_WINDOW)
            messages.success(
                request, "Grazie! Ti rispondiamo il prima possibile."
            )
            return redirect("home:demo")
    return render(request, "home/demo.html", {
        "form": form, "contact_email": settings.CONTACT_EMAIL,
    })


def privacy(request):
    """Informativa sulla privacy (art. 13 GDPR)."""
    return render(request, "home/privacy.html", {
        "legal_name": settings.LEGAL_NAME,
        "legal_address": settings.LEGAL_ADDRESS,
        "legal_vat": settings.LEGAL_VAT,
        "contact_email": settings.CONTACT_EMAIL,
    })
