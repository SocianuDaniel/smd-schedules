import localflavor.it.forms as ita_forms
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm, AuthenticationForm, PasswordResetForm, \
    SetPasswordForm
from django.utils.translation import gettext_lazy as _
from django_countries.fields import CountryField
from django_countries.widgets import CountrySelectWidget
from django_recaptcha.fields import ReCaptchaField
from localflavor.it import it_region
from phonenumber_field.formfields import PhoneNumberField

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
    pass


class MySetFasswordForm(AddCSSClassToFormFields, SetPasswordForm):
    """Form for password set"""
    pass