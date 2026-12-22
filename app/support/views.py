from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from scheduling.views import company_required

from . import services
from .forms import ReplyForm, TicketForm
from .models import Ticket

NEW_LIMIT = 5            # ticket nuovi per utente...
NEW_WINDOW = 60 * 60     # ...all'ora


def _ticket(request, pk):
    """Solo i ticket della propria azienda."""
    return get_object_or_404(
        Ticket.objects.select_related("opened_by"),
        pk=pk, company=request.company,
    )


@company_required
def ticket_list(request):
    tickets = Ticket.objects.filter(company=request.company)
    return render(request, "support/list.html", {
        "tickets": tickets,
        "open_count": tickets.exclude(status=Ticket.CLOSED).count(),
    })


@company_required
def ticket_new(request):
    form = TicketForm(request.POST or None)
    key = f"ticket-new:{request.user.pk}"
    if request.method == "POST":
        if cache.get(key, 0) >= NEW_LIMIT:
            form.add_error(None, "Hai aperto molti ticket in poco tempo: "
                                 "riprova tra un'ora.")
        elif form.is_valid():
            data = form.cleaned_data
            ticket = services.open_ticket(
                request.user, request.company, data["category"],
                data["subject"], data["body"],
            )
            if not cache.add(key, 1, NEW_WINDOW):
                try:
                    cache.incr(key)
                except ValueError:
                    cache.set(key, 1, NEW_WINDOW)
            messages.success(
                request, "Ticket aperto. Ti avviseremo quando rispondiamo."
            )
            return redirect(ticket)
    return render(request, "support/new.html", {"form": form})


@company_required
def ticket_detail(request, pk):
    ticket = _ticket(request, pk)
    form = ReplyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.owner_reply(ticket, request.user, form.cleaned_data["body"])
        messages.success(request, "Messaggio inviato.")
        return redirect(ticket)
    return render(request, "support/detail.html", {
        "ticket": ticket, "form": form,
        "thread": ticket.messages.select_related("author"),
    })


@company_required
@require_POST
def ticket_close(request, pk):
    ticket = _ticket(request, pk)
    services.close(ticket)
    messages.success(request, "Ticket chiuso.")
    return redirect(ticket)


@company_required
@require_POST
def ticket_reopen(request, pk):
    ticket = _ticket(request, pk)
    services.reopen(ticket)
    messages.success(request, "Ticket riaperto.")
    return redirect(ticket)
