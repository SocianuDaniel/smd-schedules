from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
import core
from django.contrib.auth.views import (
    LoginView, PasswordChangeView, PasswordChangeDoneView, LogoutView,
    PasswordResetView, PasswordResetDoneView,
    PasswordResetConfirmView, PasswordResetCompleteView)

from django.shortcuts import get_object_or_404, Http404, redirect, HttpResponse
from django.urls import reverse_lazy




@login_required
def dashboard(request):
    owner = get_object_or_404(core.models.Owner, user=request.user)
    return render(request, 'dash/dash.html', {'owner': owner})


class UpdateContactInfoView(core.views.MyUpdateClass):
    form_class = core.forms.ContactInfoForm
    model = get_user_model()
    success_url = reverse_lazy('home:dash')
    app_name = 'home'

    def get_object(self, queryset=None):
        obj = get_object_or_404(core.models.ContactInfo, user=self.request.user)
        return obj


class UpdateProfileInfoView(core.views.MyUpdateClass):
    """view for update the profile info"""

    form_class = core.forms.FormUpdateProfile
    success_url = reverse_lazy('dash:dash')
    model = get_user_model()
    app_name = 'home'

    def get_object(self, queryset=None):
        owner = get_object_or_404(core.models.Owner, user=self.request.user)
        obj = get_object_or_404(core.models.OwnerProfile, owner=owner)
        return obj


class MyLoginView(LoginView):
    """Custom login view"""

    template_name = 'registration/login.html'
    form_class = core.forms.MyLoginForm


class MyPasswordChangeView(PasswordChangeView):
    template_name = 'core/base/form.html'
    form_class = core.forms.MyPasswordChangeForm
    success_url = reverse_lazy("dash:user-change-password-done")


class MyPasswordResetView(PasswordResetView):
    """View for password reset"""
    template_name = "registration/password_reset.html"
    form_class = core.forms.MyPasswordResetForm
    success_url = reverse_lazy('dash:user-password-reset-done')
    email_template_name = "registration/my_password_reset_email.html"


class MyPasswordResetConfirmView(PasswordResetConfirmView):
    """View For set the new password"""
    template_name = "registration/reset_password_confirm.html"
    form_class = core.forms.MySetFasswordForm
    success_url = reverse_lazy('dash:user-password-reset-complete')


class MyPasswordResetCompleteView(PasswordResetCompleteView):
    """View for password reset complete"""
    template_name = "registration/my_password_reset_complete.html"


class MyPasswordResetDoneView(PasswordResetDoneView):
    template_name = 'registration/my_password_reset_done.html'


class MyLogoutView(LogoutView):
    template_name = 'registration/logout.html'
    next_page = reverse_lazy('dash:user-login')


class MyPasswordChangeDoneView(PasswordChangeDoneView):
    template_name = "registration/change_password_done.html"
