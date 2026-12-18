from django.shortcuts import render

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
