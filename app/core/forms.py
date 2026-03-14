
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
from django import forms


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


class ContactInfoForm(AddCSSClassToFormFields, forms.ModelForm):
    """form for creating contact info """

    zip_code = ita_forms.ITZipCodeField()
    province_name = ita_forms.ITProvinceSelect()
    region_name = ita_forms.ITRegionSelect()
    social_security_number = ita_forms.ITSocialSecurityNumberField(required=False)
    vat_number = ita_forms.ITVatNumberField(required=False)

    class Meta:
        model = core.models.ContactInfo
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        users = get_user_model().objects.all().filter(id=self.request.user.id)
        self.fields['user'].queryset = users

    def clean(self):
        cleaned_data = super().clean()
        cf = cleaned_data.get('social_security_number')
        iva = cleaned_data.get('vat_number')
        region = cleaned_data.get('region_name')
        prov = cleaned_data.get('province_name')
        phone1 = cleaned_data.get('phone_number1')
        phone2 = cleaned_data.get('phone_number2')
        provincii = it_region.REGION_PROVINCES[region]
        if prov not in provincii:
            raise ValidationError(_('provincia deve esere una  in {}'.format(provincii)))
        if not cf and not iva:
            raise ValidationError(_('Devi inserire o il Codice Fiscale o la Partita Iva !!!!'))
        if not phone1 and not phone2:
            raise ValidationError(_('Devi inserire almeno un numero di telefono !!!!'))
        return cleaned_data
