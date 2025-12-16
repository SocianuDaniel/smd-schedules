from core import forms
from django.shortcuts import render, redirect
from django.contrib.sites.shortcuts import get_current_site
from django.contrib.auth import get_user_model
from core import models
from django.template.loader import render_to_string
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
from django.http import HttpResponseBadRequest
from app import tasks
from .tokens import account_activation_token
from django.conf import settings
from django.contrib.auth import logout
import os
# Create your views here.


def owner_register(request):
    """Function to register a new owner"""


    if request.method == "POST":
        form = forms.OwnerCreationForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            password1 = form.cleaned_data['password1']

            user = get_user_model().objects.create_user(
                email=email, password=password1
            )
            if user:
                owner = models.Owner()
                owner.user = user

                # Send email confirmation

                current_site = get_current_site(request)
                subject = 'Attiva il tuo account su smdonline.net!'
                port = ""
                if settings.DEBUG:
                    port = ":8000"
                message = render_to_string('owner/account_activation_email.html', {
                    'user': user,
                    'domain': current_site.domain,
                    'port': port,
                    'uid': urlsafe_base64_encode(force_bytes(user.pk)),
                    'token': account_activation_token.make_token(user),
                })

                owner.save()
                tasks.send_html_email.delay(subject,
                                            message,
                                            "noreplay@smdonline.net",
                                            [user.email]
                                            )

                return redirect('owner:registration-complete')

        return render(request, 'owner/register.html', {'form': form})
    else:

        form = forms.OwnerCreationForm()
        return render(request, 'owner/register.html', {'form': form})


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
        subject = 'Benvenuto su smdonline.net – il tuo account è attivo! !'

        current_site = get_current_site(request)
        port = ""
        if settings.DEBUG:
            port = ":8000"
        message = render_to_string('owner/activation_complete_email.html', {
            'user': user,
            'port': port,
            'domain': current_site.domain,
        })

        tasks.send_html_email.delay(subject,
                                    message,
                                    "noreplay@smdonline.net",
                                    [user.email]
                                    )
        return redirect('owner:activation-complete')
    else:
        return HttpResponseBadRequest('Activation link is invalid!')

