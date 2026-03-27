from django.utils.translation import gettext_lazy as _
from django.views.generic import CreateView, ListView, UpdateView, DetailView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
# from django.shortcuts import  get_object_or_404, Http404, redirect, HttpResponse
from django.urls import reverse_lazy
from django.contrib import messages
from . import models


class PassRequestToFormViewMixin:
    title = ""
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
        obj = _('new')
        if self.object:
            obj = self.object
        if self.model:
            name=self.model.__name__
        context["title"] = _('{}  {} {}'.format(self.action, obj, name))
        context['back_url'] = reverse_lazy('{}:dash'.format(self.app_name))
        return context


class MyBaseClass(LoginRequiredMixin, PassRequestToFormViewMixin):
    """base edit view format"""
    template_name = 'core/base/form.html'


class MyUpdateClass(MyBaseClass, UpdateView):
    """Update base"""
    action = _('update')

    def dispatch(self, request, *args, **kwargs):
        owner = models.Owner.objects.filter(user=request.user).first()
        # inst = self.model.objects.filter(id=self.kwargs.get('pk')).first()
        inst = self.get_object()
        print(inst.__dict__)
        print(owner.__dict__)
        if 'owner_id' in inst.__dict__:

            if owner.user == instr:
                return super().dispatch(request, *args, **kwargs)
        elif inst == request.user:
            return super().dispatch(request, *args, **kwargs)

        messages.add_message(request, messages.ERROR, _('stai cercando di cambiare un ojjecto che non e tuo '))
        return redirect(self.success_url)

class MyDetailView(MyBaseClass, DetailView):
    """Detail Base"""
    template_name = 'core/base/view_base.html'
    action = 'view'

