
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm, AuthenticationForm, PasswordResetForm, \
    SetPasswordForm

from django_recaptcha.fields import ReCaptchaField
from app import tasks
from django.contrib.sites.shortcuts import get_current_site
from django.template.loader import render_to_string
from core.tokens import account_activation_token
from django.utils.http import   urlsafe_base64_encode
from django.utils.encoding import force_bytes, force_str
from django.conf import settings
from django_countries.fields import CountryField
from django_countries.widgets import CountrySelectWidget
from django_recaptcha.fields import ReCaptchaField
from localflavor.it import it_region
import localflavor.it.forms as ita_forms
from phonenumber_field.formfields import PhoneNumberField
from django import forms
import core.models


class AddCSSClassToFormFields:
    """Add 'form-controll ' class to form fields"""

    def __init__(self, *args, **kwargs):
        if "request" in kwargs.keys():
            self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class OwnerCreationForm(UserCreationForm, AddCSSClassToFormFields):
    """Form for creating a owner"""
    captcha = ReCaptchaField()

    class Meta:
        model = get_user_model()
        fields = ['email', 'password1', 'password2']


class MyPasswordChangeForm(AddCSSClassToFormFields, PasswordChangeForm):
    """Form for change password"""
    pass


class MyLoginForm(AddCSSClassToFormFields, AuthenticationForm):
    """User Login Form"""
    pass


class MyPasswordResetForm(AddCSSClassToFormFields, PasswordResetForm):
    """Form for password reset"""
    captcha = ReCaptchaField()


class MySetFasswordForm(AddCSSClassToFormFields, SetPasswordForm):
    """Form for password set"""
    pass


class UpdateUserForm(AddCSSClassToFormFields, forms.ModelForm):
    class Meta:
        model = get_user_model()
        fields = ('company_name','first_name','last_name',
                  'street_name','street_number','city','zip_code','province_name','region_name',
                  'country_name','social_security_number','vat_number','legal_mail','billing_code',
                  'mobile_phone','phone'
                  )

