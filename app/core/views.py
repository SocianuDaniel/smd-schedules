from django.utils.translation import gettext_lazy as _
from django.views.generic import CreateView, ListView, UpdateView, DetailView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import  get_object_or_404, Http404, redirect, HttpResponse
from django.urls import reverse_lazy
from django.contrib import messages
from django.views.generic.base import TemplateView
from . import models
from django.contrib.auth import logout
from django.shortcuts import render


class PassRequestToFormViewMixin:
    title = ""
    title_verb = ""
    action = ""
    app_name = ""
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["action"] = self.action
        name = ""
        obj = 'nuovo'
        if getattr(self, 'object', None) is not None:
            obj = self.object
        context["title"] = '{} {}'.format(self.title_verb or self.action, obj)
        context['back_url'] = reverse_lazy('{}:dash'.format(self.app_name))
        return context

class OwnedObjectMixin:
    def get_queryset(self):
        return super().get_queryset().filter(owner__user=self.request.user)


class MyBaseClass(LoginRequiredMixin, PassRequestToFormViewMixin):
    """base edit view format"""
    template_name = 'core/base/form.html'


class MyBaseDashboard(MyBaseClass, TemplateView):
    """Base class for owner login base dashboard"""
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        owner = models.Owner.objects.filter(user=request.user).first()
        if owner:
            return super().dispatch(request, *args, **kwargs)
        if hasattr(request.user, 'staff_profile'):
            return redirect(reverse_lazy('scheduling:me'))
        logout(request)
        return redirect(reverse_lazy('home:home'))

    def get_template_names(self):
        if not self.app_name:
            raise  Http404(_('error'))

        return ['{}/dash.html'.format(self.app_name),]


class MyUpdateClass(MyBaseClass, UpdateView):
    """Update base"""
    action = 'Salva'
    title_verb = 'Modifica'

    # def dispatch(self, request, *args, **kwargs):
    #     owner = models.Owner.objects.filter(user=request.user).first()
    #     # inst = self.model.objects.filter(id=self.kwargs.get('pk')).first()
    #     inst = self.get_object()
    #     if 'owner_id' in inst.__dict__:
    #         return super().dispatch(request, *args, **kwargs)
    #     elif inst == request.user:
    #         return super().dispatch(request, *args, **kwargs)
    #
    #     messages.add_message(request, messages.ERROR, _('stai cercando di cambiare un ojjecto che non e tuo '))
    #     return redirect(self.success_url)


class MyDetailView(MyBaseClass, DetailView):
    """Detail Base"""

    action = 'view'


class MyCreateClass(MyBaseClass, CreateView):
    """Create base """
    action = 'Crea'


class MyDeleteClass(MyBaseClass, DeleteView):
    """View for deleting """
    action = 'Elimina'
    title = 'Conferma eliminazione'
    title_verb = 'Elimina'
    extra_context = {'delete': True}