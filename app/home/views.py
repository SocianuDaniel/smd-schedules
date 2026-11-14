from django.shortcuts import render

# Create your views here.
from core import models


def home(request):

    return render(request, "home/index.html")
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
