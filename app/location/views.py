

from core.forms import (
    CreateLocationForm, UpdateLocationForm,
    DeleteForm, CreateLocationForm, LocationImageFormSet
)
from django.urls import reverse_lazy
from django.contrib import messages
from django.shortcuts import  get_object_or_404
from .apps import LocationConfig as app
from core.views import  MyCreateClass, MyBaseDashboard, MyUpdateClass, MyDeleteClass, MyDetailView, OwnedObjectMixin
from core import models
from django.http import HttpResponseRedirect
from django.db import transaction
from django.utils.translation import gettext_lazy as _


class LocationDashboard(MyBaseDashboard):
    """Dashboard for the location return a list of the locations of an owner"""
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
        owner = models.Owner.objects.get(
            user=self.request.user
        )

        form.instance.owner = owner

        return super().form_valid(form)


class UpdateLocation(OwnedObjectMixin, MyUpdateClass):
    form_class = CreateLocationForm
    success_url = reverse_lazy('location:dash')
    model = models.Location
    app_name = app.name
    template_name = 'core/base/form.html'

    def dispatch(self, request, *args, **kwargs):





class DeleteLocation(OwnedObjectMixin, MyUpdateClass):
    """Class For deleteng a location"""
    success_url = reverse_lazy('{}:dash'.format(app.name))
    app_name = app.name
    model = models.Location
    form_class = DeleteForm


class LocationImagesUpdateView(MyDetailView):
    template_name = "location/location_images_form.html"
    context_object_name = "location"
    model = models.Location
    app_name = app.name

    def get_queryset(self):
        return self.model.objects.with_owner().by_owner(self.request.user.owner)

    def get_success_url(self):
        return reverse_lazy("{}:images-update".format(self.app_name), kwargs={"slug": self.object.slug})

    def get_formset(self):
        if self.request.method == "POST":
            return LocationImageFormSet(
                self.request.POST,
                self.request.FILES,
                instance=self.object,
                prefix="images",
            )
        return LocationImageFormSet(
            instance=self.object,
            prefix="images",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["image_formset"] = kwargs.get("image_formset") or self.get_formset()
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        formset = self.get_formset()

        if formset.is_valid():
            with transaction.atomic():
                formset.save()
            messages.success(request, _("Images updated successfully."))
            return HttpResponseRedirect(self.get_success_url())

        messages.error(request, _("Please correct the errors below."))
        return self.render_to_response(self.get_context_data(image_formset=formset))