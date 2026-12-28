from django.conf import settings
from django.db import models
from django.urls import reverse


class Ticket(models.Model):
    """Richiesta di assistenza aperta da un titolare."""

    OPEN = "open"          # in attesa di una risposta dell'assistenza
    ANSWERED = "answered"  # l'assistenza ha risposto: tocca al titolare
    CLOSED = "closed"
    STATUSES = [
        (OPEN, "Aperto"),
        (ANSWERED, "Risposto"),
        (CLOSED, "Chiuso"),
    ]

    PROBLEM = "problem"
    QUESTION = "question"
    IDEA = "idea"
    ACCOUNT = "account"
    CATEGORIES = [
        (PROBLEM, "Segnalo un problema"),
        (QUESTION, "Ho una domanda"),
        (IDEA, "Suggerimento"),
        (ACCOUNT, "Account e fatturazione"),
    ]

    company = models.ForeignKey(
        "scheduling.Company", on_delete=models.CASCADE,
        related_name="tickets",
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name="tickets",
    )
    subject = models.CharField("oggetto", max_length=120)
    category = models.CharField(
        "tipo", max_length=10, choices=CATEGORIES, default=QUESTION
    )
    status = models.CharField(
        "stato", max_length=10, choices=STATUSES, default=OPEN
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated", "-id"]
        verbose_name = "ticket"
        verbose_name_plural = "ticket"

    def __str__(self):
        return f"#{self.pk} {self.subject}"

    def get_absolute_url(self):
        return reverse("support:detail", args=[self.pk])


class TicketMessage(models.Model):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name="messages"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="ticket_messages",
    )
    from_support = models.BooleanField(default=False)
    body = models.TextField("messaggio", max_length=4000)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "id"]
        verbose_name = "messaggio"
        verbose_name_plural = "messaggi"

    def __str__(self):
        who = "Assistenza" if self.from_support else "Titolare"
        return f"{who}: {self.body[:40]}"
