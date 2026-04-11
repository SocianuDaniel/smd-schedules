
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
from django.utils.text import slugify
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

class AddCSSClassToFormFields:
    """Add 'form-controll ' class to form fields"""
    class_name = 'form-control'
    def __init__(self, *args, **kwargs):
        if "request" in kwargs.keys():
            self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = self.class_name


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
        fields = ('company_name', 'first_name', 'last_name',
                  'street_name', 'street_number','city', 'zip_code','province_name', 'region_name',
                  'country_name', 'social_security_number', 'vat_number', 'legal_mail', 'billing_code',
                  'mobile_phone', 'phone'
                  )


class CreateLocationForm(AddCSSClassToFormFields, forms.ModelForm):
    """Form to create a location for a owner"""

    class Meta:
        model = core.models.Location
        exclude = ('owner',)


    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()
        if len(name) < 3:
            raise ValidationError(_("The location name must contain at least 3 characters."))
        return name

    def clean_city(self):
        city = self.cleaned_data.get("city", "").strip()
        return city

    def clean_email(self):
        email = self.cleaned_data.get("email", "")
        if email:
            email = email.strip().lower()
        return email

    def clean_slug(self):
        slug = self.cleaned_data.get("slug", "").strip()

        if slug:
            slug = slugify(slug)

            qs = core.models.Location.objects.filter(slug=slug)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)

            if qs.exists():
                raise ValidationError(_("This slug is already in use."))

        return slug

    def clean(self):
        cleaned_data = super().clean()

        city = cleaned_data.get("city")
        province_name = cleaned_data.get("province_name")
        region_name = cleaned_data.get("region_name")
        show_in_search_home = cleaned_data.get("show_in_search_home")

        if show_in_search_home:
            if not city:
                self.add_error("city", _("City is required if the location must appear in homepage search."))
            if not province_name:
                self.add_error("province_name",
                               _("Province is required if the location must appear in homepage search."))
            if not region_name:
                self.add_error("region_name", _("Region is required if the location must appear in homepage search."))

        return cleaned_data


class UpdateLocationForm(CreateLocationForm):
    class Meta:
        model = core.models.Location
        exclude = ['owner', 'slug']


class DeleteForm(AddCSSClassToFormFields, forms.Form):
    pass
