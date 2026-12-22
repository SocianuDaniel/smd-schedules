from core import forms
from django.shortcuts import render, redirect
from django.contrib.sites.shortcuts import get_current_site
from django.contrib.auth import get_user_model
from core import models
from django.template.loader import render_to_string
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
from app import tasks
from core.tokens import account_activation_token
from django.conf import settings
from django.contrib.auth import logout

# Create your views here.


def owner_register(request):
    """Function to register a new owner"""

    logout(request)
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
                token = account_activation_token.make_token(user)
                print(token)
                message = render_to_string('registration/account_activation_email.html', {
                    'user': user,
                    'domain': current_site.domain,
                    'protocol': 'https' if request.is_secure() else 'http',
                    'port': port,
                    'uid': urlsafe_base64_encode(force_bytes(user.pk)),
                    'token': token,
                })

                owner.save()
                tasks.send_html_email.delay(subject,
                                            message,
                                            settings.DEFAULT_FROM_EMAIL,
                                            [user.email]
                                            )

                return redirect('owner:registration-complete')

        return render(request, 'owner/register.html', {'form': form})
    else:

        form = forms.OwnerCreationForm()
        return render(request, 'owner/register.html', {'form': form})




