

from core.forms import (
    CreateLocationForm, UpdateLocationForm,
    DeleteForm, CreateLocationForm, LocationImageFormSet
)
from django.urls import reverse_lazy
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.db.models import ProtectedError
from scheduling import plans, services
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

    def _limit_reached(self):
        """Il piano limita il numero di sedi (controllo lato server)."""
        company = services.get_or_create_company(self.request.user)
        if company is not None and not plans.can_add_location(company):
            messages.error(
                self.request,
                _("Your plan does not allow adding more locations."),
            )
            return True
        return False

    def get(self, request, *args, **kwargs):
        if self._limit_reached():
            return redirect(self.success_url)
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if self._limit_reached():
            return redirect(self.success_url)
        return super().post(request, *args, **kwargs)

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






class DeleteLocation(OwnedObjectMixin, MyDeleteClass):
    """Class For deleteng a location"""
    success_url = reverse_lazy('{}:dash'.format(app.name))
    app_name = app.name
    model = models.Location
    # Serve: i form della base ricevono `request` (vedi AddCSSClassToFormFields).
    form_class = DeleteForm

    def form_valid(self, form):
        try:
            return super().form_valid(form)
        except ProtectedError:
            messages.error(
                self.request,
                _("This location has shifts and cannot be deleted."),
            )
            return redirect(self.success_url)


class LocationImagesUpdateView(OwnedObjectMixin, MyDetailView):
    template_name = "location/location_images_form.html"
    context_object_name = "location"
    model = models.Location
    app_name = app.name

    def get_queryset(self):
        return super().get_queryset().with_owner()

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