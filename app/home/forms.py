from django import forms
from django_recaptcha.fields import ReCaptchaField

from core.forms import AddCSSClassToFormFields


class ContactForm(AddCSSClassToFormFields, forms.Form):
    """Richiesta di informazioni dalla pagina demo."""
    name = forms.CharField(label="Nome", max_length=80)
    email = forms.EmailField(label="Email", max_length=120)
    company = forms.CharField(
        label="Azienda (facoltativo)", max_length=120, required=False
    )
    message = forms.CharField(
        label="Cosa vuoi sapere?", max_length=2000,
        widget=forms.Textarea(attrs={"rows": 5}),
    )
    # Campo trappola: i visitatori non lo vedono, i bot lo compilano.
    contact_ref = forms.CharField(required=False, widget=forms.TextInput(
        attrs={"tabindex": "-1", "autocomplete": "off"}))
    captcha = ReCaptchaField()

    def clean_contact_ref(self):
        if self.cleaned_data.get("contact_ref"):
            raise forms.ValidationError("Richiesta non valida.")
        return ""
