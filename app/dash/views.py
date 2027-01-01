from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import get_user_model
from django.contrib.auth.views import (
    LoginView, PasswordChangeView, PasswordChangeDoneView, LogoutView,
    PasswordResetView, PasswordResetDoneView,
    PasswordResetConfirmView, PasswordResetCompleteView)
from django.urls import reverse_lazy
from django.contrib.auth import logout
from core.tokens import account_activation_token
from django.utils.http import  urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site
from django.template.loader import render_to_string
from app import tasks
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.utils.http import   urlsafe_base64_encode
from core.views import MyUpdateClass, MyDetailView, MyBaseDashboard
import core
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required

from . import gdpr, throttle
from datetime import timedelta

from django.utils import timezone
from scheduling import leave as scheduling_leave
from scheduling import plans as scheduling_plans
from scheduling import services as scheduling_services
from .apps import DashConfig as app


class Dashboard(MyBaseDashboard):
    app_name = app.name
    action = 'dashboard'
    model = core.models.Owner
    object = 'view'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        owner = get_object_or_404(core.models.Owner, user=self.request.user)
        context['owner'] = owner
        company = scheduling_services.get_or_create_company(
            self.request.user)
        now = timezone.now()
        today = scheduling_services.business_day(now, company.tz)
        calendar_day = timezone.localdate(now, company.tz)
        monday = scheduling_services.parse_week(
            self.request.GET.get('week'), today)
        context.update({
            'company': company,
            'monday': monday,
            'sunday': monday + timedelta(days=6),
            'prev_week': monday - timedelta(days=7),
            'next_week': monday + timedelta(days=7),
            'this_week': scheduling_services.monday_of(today),
            'stats': scheduling_services.dashboard(company, monday, now),
            'max_staff': scheduling_plans.limit(company, 'max_staff'),
            'plan_label': scheduling_plans.label(company),
            'balances_to_renew': scheduling_leave.balances_to_renew(
                company, calendar_day),
            'today': calendar_day,
        })
        return context
# @login_required
# def dashboard(request):
#     owner = None
#     try:
#         owner = core.models.Owner.objects.get(user=request.user)
#         return render(request, 'dash/dash.html', {'owner': owner,'maria': 'maria'})
#     except core.models.Owner.DoesNotExist:
#         logout(request)
#         return redirect(reverse_lazy('home:home'))



def activate(request, uidb64, token):
    logout(request)
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = get_user_model().objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, get_user_model().DoesNotExist):
        user = None

    if user is not None and account_activation_token.check_token(user, token):
        user.is_active = True
        user.save()
        subject = 'Benvenuto su Bacheko – il tuo account è attivo!'

        current_site = get_current_site(request)
        port = ""
        if settings.DEBUG:
            port = ":8000"
        message = render_to_string('registration/activation_complete_email.html', {
            'user': user,
            'port': port,
            'protocol': 'https' if request.is_secure() else 'http',
            'domain': current_site.domain,
        })

        tasks.send_html_email.delay(subject,
                                    message,
                                    settings.DEFAULT_FROM_EMAIL,
                                    [user.email]
                                    )
        return redirect('smd-dash:activation-complete')
    else:
        return HttpResponseBadRequest('Activation link is invalid!')




class UpdateProfileInfoView(MyUpdateClass):
    """view for update the profile info"""

    form_class = core.forms.UpdateUserForm
    success_url = reverse_lazy('smd-dash:profile-view')
    model = get_user_model()
    app_name = 'home'
    template_name = 'dash/profile/update.html'

    def get_object(self, queryset=None):
        owner = get_object_or_404(core.models.Owner, user=self.request.user)
        if owner:
            return self.request.user
        return None


class MyLoginView(LoginView):
    """Custom login view, con blocco temporaneo dopo troppi errori."""

    template_name = 'registration/login.html'
    form_class = core.forms.MyLoginForm

    def post(self, request, *args, **kwargs):
        if throttle.is_blocked(request):
            form = self.get_form()
            form.add_error(None, throttle.MESSAGE)
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        throttle.record_failure(self.request)
        return super().form_invalid(form)

    def form_valid(self, form):
        throttle.reset(self.request)
        return super().form_valid(form)

    def get_success_url(self):
        # I dipendenti non hanno l'area del titolare: vanno ai propri orari.
        url = self.get_redirect_url()
        if url:
            return url
        if hasattr(self.request.user, 'staff_profile'):
            return reverse_lazy('scheduling:me')
        user = self.request.user
        if (user.consultant_accesses.exists()
                and not core.models.Owner.objects.filter(user=user).exists()):
            return reverse_lazy('scheduling:consultant-home')
        return super().get_success_url()


class MyPasswordChangeView(PasswordChangeView):
    template_name = 'core/base/form.html'
    form_class = core.forms.MyPasswordChangeForm
    success_url = reverse_lazy("smd-dash:user-change-password-done")
    extra_context = {
        'title': 'Cambia password',
        'action': 'Salva password',
        'back_url': reverse_lazy('smd-dash:dash'),
    }


class MyPasswordResetView(PasswordResetView):
    """View for password reset"""
    template_name = "registration/password_reset.html"
    form_class = core.forms.MyPasswordResetForm
    success_url = reverse_lazy('smd-dash:user-password-reset-done')
    email_template_name = "registration/my_password_reset_email.html"
    def form_valid(self, form):
        email = form.cleaned_data["email"]
        try:

            user = get_user_model().objects.get(email__iexact=email, is_active=True)
        except (TypeError, ValueError, OverflowError, get_user_model().DoesNotExist):
            user = None
        if user and  user.has_usable_password():  # skip se no password valida

            current_site = get_current_site(self.request)

            subject = 'Reset della password su Bacheko'

            port = ""
            if settings.DEBUG:
                port = ":8000"
            from django.contrib.auth.tokens import default_token_generator

            token = default_token_generator.make_token(user)

            protocol = "https" if self.request.is_secure() else "http"
            uidb64 = urlsafe_base64_encode(force_bytes(user.pk))

            message = render_to_string('registration/my_password_reset_email.html', {
                    "user": user,
                    "uid": uidb64,
                    "token": token,
                    "port": port,
                    "protocol": protocol,
                    "domain": current_site.domain,
                    "site_name": current_site.name
            })
            tasks.send_html_email.delay(subject,
                                    message,
                                    settings.DEFAULT_FROM_EMAIL,
                                    [user.email])

        return HttpResponseRedirect(self.get_success_url())


class MyPasswordResetConfirmView(PasswordResetConfirmView):
    """View For set the new password"""
    template_name = "registration/reset_password_confirm.html"
    form_class = core.forms.MySetFasswordForm
    success_url = reverse_lazy('smd-dash:user-password-reset-complete')


class MyPasswordResetCompleteView(PasswordResetCompleteView):
    """View for password reset complete"""
    template_name = "registration/my_password_reset_complete.html"


class MyPasswordResetDoneView(PasswordResetDoneView):
    template_name = 'registration/my_password_reset_done.html'


class MyLogoutView(LogoutView):
    template_name = 'registration/logout.html'
    next_page = reverse_lazy('home:home')


class MyPasswordChangeDoneView(PasswordChangeDoneView):
    template_name = "registration/change_password_done.html"


class MyProfileDetailView(MyDetailView):
    template_name = 'dash/profile/view.html'

    def get_context_data(self, **kwargs):
        from django.utils import timezone

        from scheduling import charts, services
        context = super().get_context_data(**kwargs)
        company = services.get_or_create_company(self.request.user)
        today = services.business_day(timezone.now(), company.tz)
        context['company'] = company
        context['charts'] = charts.owner_charts(company, today)
        return context

    def get_object(self, queryset=None):
        owner = get_object_or_404(core.models.Owner, user=self.request.user)
        self.model=owner
        return owner

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        owner = core.models.Owner.objects.filter(user=request.user).first()
        if owner:
            return super().dispatch(request, *args, **kwargs)
        logout(request)
        return redirect(reverse_lazy('home:home'))


# --- dati personali (GDPR) -------------------------------------------------

@login_required
def privacy_data(request):
    """Esporta i miei dati / elimina il mio account."""
    from scheduling import services
    from scheduling.models import StaffMember
    is_staff_person = StaffMember.objects.filter(
        user=request.user, is_active=True).exists()
    company = None
    if not is_staff_person:
        company = services.get_or_create_company(request.user)
    return render(request, "dash/profile/privacy.html", {
        "deletion_date": gdpr.deletion_date(company),
        "is_staff_person": is_staff_person,
        "can_delete": gdpr.can_delete(request.user) and not is_staff_person,
    })


@login_required
def data_export(request):
    from django.http import HttpResponse
    from scheduling import services
    from scheduling.models import StaffMember

    person = StaffMember.objects.filter(
        user=request.user).select_related("company").first()
    if person is not None:
        data = gdpr.export_staff(request.user, person)
    else:
        company = services.get_or_create_company(request.user)
        if company is None:
            return redirect("home:home")
        data = gdpr.export_owner(request.user, company)
    body = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    response = HttpResponse(body, content_type="application/json")
    day = timezone.now().strftime("%Y-%m-%d")
    response["Content-Disposition"] = (
        f'attachment; filename="bacheko-dati-{day}.json"')
    response["Cache-Control"] = "no-store"
    return response


@login_required
def account_delete(request):
    from django.contrib.auth import logout
    from scheduling import services
    from scheduling.models import StaffMember

    if StaffMember.objects.filter(user=request.user).exists():
        messages.error(request, "L'account di un dipendente lo gestisce "
                                "l'azienda: scrivi al tuo datore di lavoro.")
        return redirect("smd-dash:privacy-data")
    if not gdpr.can_delete(request.user):
        messages.error(request, "Questo account non si può eliminare da qui.")
        return redirect("smd-dash:privacy-data")
    company = services.get_or_create_company(request.user)
    if request.method != "POST" or company is None:
        return redirect("smd-dash:privacy-data")
    if throttle.is_blocked(request):
        messages.error(request, throttle.MESSAGE)
        return redirect("smd-dash:privacy-data")
    password_ok = request.user.check_password(request.POST.get("password", ""))
    typed_ok = request.POST.get("confirm", "").strip().upper() == "ELIMINA"
    if not (password_ok and typed_ok):
        if not password_ok:
            throttle.record_failure(request)
        messages.error(request, "Password o conferma non corrette: "
                                "l'account non è stato eliminato.")
        return redirect("smd-dash:privacy-data")
    when = gdpr.request_deletion(request.user, company)
    messages.success(
        request, "Eliminazione programmata per il %s. Fino ad allora puoi "
                 "annullarla da questa pagina; ti abbiamo scritto una email."
                 % timezone.localtime(when).strftime("%d/%m/%Y"))
    return redirect("smd-dash:privacy-data")


@login_required
def account_delete_cancel(request):
    from scheduling import services
    company = services.get_or_create_company(request.user)
    if (request.method == "POST" and company is not None
            and company.deletion_requested_at is not None):
        gdpr.cancel_deletion(company)
        messages.success(request, "Eliminazione annullata: il tuo account "
                                  "resta attivo.")
    return redirect("smd-dash:privacy-data")
