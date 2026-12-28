from django.contrib import admin
from django.db import transaction

from . import services
from .models import Ticket, TicketMessage


class MessageInline(admin.TabularInline):
    """Per rispondere basta aggiungere una riga: resta firmata
    come assistenza."""
    model = TicketMessage
    extra = 1
    fields = ["from_support", "author", "body", "created"]
    readonly_fields = ["from_support", "author", "created"]

    def has_change_permission(self, request, obj=None):
        return False  # i messaggi inviati non si modificano


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ["id", "subject", "company", "category", "status",
                    "updated"]
    list_filter = ["status", "category"]
    search_fields = ["subject", "company__name", "opened_by__email"]
    readonly_fields = ["company", "opened_by", "created", "updated",
                       "closed_at"]
    inlines = [MessageInline]

    def save_formset(self, request, form, formset, change):
        if formset.model is not TicketMessage:
            return super().save_formset(request, form, formset, change)
        new = formset.save(commit=False)
        with transaction.atomic():
            for message in new:
                if message.pk is None and message.body.strip():
                    message.author = request.user
                    message.from_support = True
                    message.save()
                    services.support_replied(message.ticket, message)
        formset.save_m2m()
