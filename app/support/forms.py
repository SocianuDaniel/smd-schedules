from django import forms

from core.forms import AddCSSClassToFormFields

from .models import Ticket


class TicketForm(AddCSSClassToFormFields, forms.Form):
    category = forms.ChoiceField(label="Di cosa si tratta?",
                                 choices=Ticket.CATEGORIES)
    subject = forms.CharField(label="Oggetto", max_length=120)
    body = forms.CharField(
        label="Descrivi la richiesta", max_length=4000,
        widget=forms.Textarea(attrs={"rows": 7}),
        help_text="Se è un problema, scrivi cosa stavi facendo e cosa è "
                  "successo. Non inserire password.",
    )


class ReplyForm(AddCSSClassToFormFields, forms.Form):
    body = forms.CharField(
        label="Scrivi un messaggio", max_length=4000,
        widget=forms.Textarea(attrs={"rows": 4}),
    )
