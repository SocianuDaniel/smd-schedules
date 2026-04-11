

from core.forms import CreateLocationForm, UpdateLocationForm, DeleteForm
from django.urls import reverse_lazy
from django.contrib import messages
from django.shortcuts import  get_object_or_404
from .apps import LocationConfig as app
from core.views import  MyCreateClass, MyBaseDashboard, MyUpdateClass, MyDeleteClass
from core import models


class LocationDashboard(MyBaseDashboard):
    app_name = app.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        owner = get_object_or_404(models.Owner, user=self.request.user)
        locations = models.Location.objects.filter(owner=owner)
        context['locations'] = locations
        context['owner'] = owner
        return context


class CreateLocation(MyCreateClass):
    """Create  a new Location"""
    model = models.Location
    form_class = CreateLocationForm
    success_url = reverse_lazy('{}:dash'.format(app.name))
    app_name = app.name

    def form_valid(self, form):
        self.object = form.save(commit=False)
        owner = get_object_or_404(models.Owner, user=self.request.user)

        self.object.owner = owner
        self.object.save()
        return super().form_valid(form)


class UpdateLocation(MyUpdateClass):
    form_class = UpdateLocationForm
    success_url = reverse_lazy('location:dash')
    model = models.Location
    app_name = app.name
    template_name = 'core/base/form.html'


class DeleteLocation(MyDeleteClass):
    """Class For deleteng a location"""
    success_url = reverse_lazy('{}:dash'.format(app.name))
    app_name = app.name
    model = models.Location
    form_class = DeleteForm