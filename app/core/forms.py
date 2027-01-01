
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm, AuthenticationForm, PasswordResetForm, \
    SetPasswordForm


from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaBase

from django import forms
import core.models
from django.utils.text import slugify
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.contrib.contenttypes.forms import (
    BaseGenericInlineFormSet,
    generic_inlineformset_factory,
)


class AddCSSClassToFormFields:
    """Add 'form-controll ' class to form fields"""
    class_name = 'form-control'
    default_checkbox_classes = "form-check-input"
    default_select_classes = "form-select"

    def __init__(self, *args, **kwargs):
        if "request" in kwargs.keys():
            self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, ReCaptchaBase):
                # Google riconosce il widget dalla sua classe "g-recaptcha":
                # non va sostituita con "form-control".
                continue
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", self.default_checkbox_classes)
            elif isinstance(widget, forms.Select):
                widget.attrs.setdefault("class", self.default_select_classes)
            else:
                widget.attrs['class'] = self.class_name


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
    regione = forms.ModelChoiceField(
        queryset=core.models.Regione.objects.all(),
        required=False
    )
    provincia = forms.ModelChoiceField(
        queryset=core.models.Provincia.objects.none(),
        required=False)
    comune = forms.ModelChoiceField(
        queryset=core.models.Comune.objects.none(),
        required=False
    )
    class Meta:
        model = get_user_model()
        fields = ('company_name', 'first_name', 'last_name',
                  'street_name', 'street_number','regione','provincia','comune','comune_cap',
                  'country_name', 'social_security_number', 'vat_number', 'legal_mail', 'billing_code',
                  'mobile_phone', 'phone'
                  )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        labels = {
            "company_name": "Azienda", "first_name": "Nome",
            "last_name": "Cognome", "street_name": "Via",
            "street_number": "Civico", "regione": "Regione",
            "provincia": "Provincia", "comune": "Comune",
            "comune_cap": "CAP", "country_name": "Paese",
            "social_security_number": "Codice fiscale",
            "vat_number": "Partita IVA", "legal_mail": "PEC",
            "billing_code": "Codice univoco",
            "mobile_phone": "Cellulare", "phone": "Telefono",
        }
        for name, label in labels.items():
            if name in self.fields:
                self.fields[name].label = label

        self.fields["comune_cap"].queryset = core.models.ComuneCap.objects.none()

        regione_id = self.data.get("regione") or self.initial.get("regione")
        provincia_id = self.data.get("provincia") or self.initial.get("provincia")
        comune_id = self.data.get("comune") or self.initial.get("comune")

        if regione_id:
            self.fields["provincia"].queryset = core.models.Provincia.objects.filter(
                regione_id=regione_id
            ).order_by("nome")

        if provincia_id:
            self.fields["comune"].queryset = core.models.Comune.objects.filter(
                provincia_id=provincia_id
            ).order_by("denominazione")

        if comune_id:
            self.fields["comune_cap"].queryset = core.models.ComuneCap.objects.filter(
                comune_id=comune_id
            ).order_by("cap")

        if self.instance.pk and self.instance.comune_cap_id:
            comune = self.instance.comune_cap.comune
            provincia = comune.provincia
            regione = comune.regione

            self.fields["provincia"].queryset = core.models.Provincia.objects.filter(
                regione=regione
            ).order_by("nome")

            self.fields["comune"].queryset = core.models.Comune.objects.filter(
                provincia=provincia
            ).order_by("denominazione")

            self.fields["comune_cap"].queryset = core.models.ComuneCap.objects.filter(
                comune=comune
            ).order_by("cap")

            self.initial["regione"] = regione.pk
            self.initial["provincia"] = provincia.pk
            self.initial["comune"] = comune.pk

    def clean(self):
        cleaned_data = super().clean()
        regione = cleaned_data.get("regione")
        provincia = cleaned_data.get("provincia")
        comune = cleaned_data.get("comune")
        comune_cap = cleaned_data.get("comune_cap")

        if provincia and regione and provincia.regione_id != regione.id:
            self.add_error("provincia", "La provincia non appartiene alla regione selezionata.")

        if comune and provincia and comune.provincia_id != provincia.id:
            self.add_error("comune", "Il comune non appartiene alla provincia selezionata.")

        if comune_cap and comune and comune_cap.comune_id != comune.id:
            self.add_error("comune_cap", "Il CAP non appartiene al comune selezionato.")

        return cleaned_data


class StaffProfileForm(UpdateUserForm):
    """Profilo del dipendente: nome, recapiti e indirizzo (niente dati fiscali)."""

    class Meta(UpdateUserForm.Meta):
        fields = ('first_name', 'last_name', 'mobile_phone', 'phone',
                  'street_name', 'street_number', 'regione', 'provincia',
                  'comune', 'comune_cap')


LOCATION_LABELS = {
    "name": "Nome della sede",
    "city": "Comune",
    "province_name": "Provincia",
    "region_name": "Regione",
    "country_name": "Paese",
    "email": "Email",
    "phone": "Telefono",
    "description": "Descrizione",
    "show_in_search_home": "Mostra nella ricerca",
    "slug": "Indirizzo della pagina",
}


class CreateLocationForm(AddCSSClassToFormFields, forms.ModelForm):
    """Form to create a location for a owner"""

    class Meta:
        model = core.models.Location
        exclude = ('owner',)
        labels = LOCATION_LABELS

    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()
        if len(name) < 3:
            raise ValidationError(_("Il nome della sede deve avere almeno 3 caratteri."))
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
                raise ValidationError(_("Questo indirizzo è già in uso."))

        return slug

    def clean(self):
        cleaned_data = super().clean()

        city = cleaned_data.get("city")
        province_name = cleaned_data.get("province_name")
        region_name = cleaned_data.get("region_name")
        show_in_search_home = cleaned_data.get("show_in_search_home")

        if show_in_search_home:
            if not city:
                self.add_error("city", _("Indica il comune se la sede deve comparire nella ricerca."))
            if not province_name:
                self.add_error("province_name",
                               _("Indica la provincia se la sede deve comparire nella ricerca."))
            if not region_name:
                self.add_error("region_name", _("Indica la regione se la sede deve comparire nella ricerca."))

        return cleaned_data


class UpdateLocationForm(CreateLocationForm):
    class Meta:
        model = core.models.Location
        exclude = ['owner', 'slug']
        labels = LOCATION_LABELS


class DeleteForm(AddCSSClassToFormFields, forms.Form):
    pass


class MediaImageForm(forms.ModelForm):
    set_as_cover = forms.BooleanField(
        required=False,
        label=_("Usa come copertina"),
    )

    class Meta:
        model = core.models.MediaImage
        fields = [
            "title",
            "image",
            "alt_text",
            "sort_order",
            "is_active",
        ]
        labels = {
            "title": "Titolo",
            "image": "Immagine",
            "alt_text": "Testo alternativo",
            "sort_order": "Ordine",
            "is_active": "Attiva",
        }
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "image": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "alt_text": forms.TextInput(attrs={"class": "form-control"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance.pk and self.instance.purpose == core.models.MediaImage.Purpose.COVER:
            self.fields["set_as_cover"].initial = True


class BaseLocationImageFormSet(BaseGenericInlineFormSet):
    MAX_GALLERY_IMAGES = 5

    def clean(self):
        super().clean()

        if any(self.errors):
            return

        cover_count = 0
        gallery_count = 0

        for form in self.forms:
            if not hasattr(form, "cleaned_data"):
                continue

            if not form.cleaned_data:
                continue

            if form.cleaned_data.get("DELETE", False):
                continue

            image = form.cleaned_data.get("image") or getattr(form.instance, "image", None)
            is_active = form.cleaned_data.get("is_active", True)
            set_as_cover = form.cleaned_data.get("set_as_cover", False)

            if not image or not is_active:
                continue

            if set_as_cover:
                cover_count += 1
            else:
                gallery_count += 1

        if cover_count > 1:
            raise ValidationError(
                _("Ogni sede può avere una sola immagine di copertina attiva.")
            )

        if gallery_count > self.MAX_GALLERY_IMAGES:
            raise ValidationError(
                _("Puoi caricare al massimo %(max)s immagini per sede.") % {
                    "max": self.MAX_GALLERY_IMAGES
                }
            )

    def save(self, commit=True):
        instances = super().save(commit=False)

        selected_cover_form = None
        active_forms = []

        for form in self.forms:
            if not hasattr(form, "cleaned_data"):
                continue

            if not form.cleaned_data or form.cleaned_data.get("DELETE", False):
                continue

            active_forms.append(form)

            if form.cleaned_data.get("set_as_cover") and form.cleaned_data.get("is_active", True):
                selected_cover_form = form

        for obj in self.deleted_objects:
            obj.delete()

        for form in active_forms:
            instance = form.instance

            if form.cleaned_data.get("is_active", True):
                if selected_cover_form and form is selected_cover_form:
                    instance.purpose = core.models.MediaImage.Purpose.COVER
                else:
                    instance.purpose = core.models.MediaImage.Purpose.GALLERY

            if commit:
                instance.save()

        if commit:
            self.save_m2m()

        return [form.instance for form in active_forms]


LocationImageFormSet = generic_inlineformset_factory(
    model=core.models.MediaImage,
    form=MediaImageForm,
    formset=BaseLocationImageFormSet,
    fields=[
        "title",
        "image",
        "alt_text",
        "sort_order",
        "is_active",
    ],
    extra=1,
    can_delete=True,
    max_num=6,
)