from datetime import datetime, time, timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from core.forms import AddCSSClassToFormFields

from . import plans, services
from .models import (
    Company, Contract, LeaveBalance, ShiftSwap, StaffMember, Task,
    TimeOffRequest, WEEKDAYS, WorkShift,
)


class InlineCheckboxes(forms.CheckboxSelectMultiple):
    """Caselle in fila con l'etichetta per intero (le sedi)."""
    template_name = "scheduling/widgets/checks.html"


class StaffForm(AddCSSClassToFormFields, forms.ModelForm):
    class Meta:
        model = StaffMember
        fields = [
            "first_name", "last_name", "email", "job_title", "locations",
            "manages", "is_active", "end_date",
        ]
        widgets = {
            "locations": InlineCheckboxes,
            "manages": InlineCheckboxes,
            "end_date": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {
            "end_date": "Se la persona lascia l'azienda: fino a questo "
                        "giorno compare negli orari, dopo no. I turni "
                        "successivi vengono tolti e segnati da "
                        "riassegnare. Lo storico resta consultabile.",
        }

    def clean(self):
        cleaned = super().clean()
        today = timezone.localdate(timezone=self.company.tz)
        end_date = cleaned.get("end_date")
        if cleaned.get("is_active") is False and not end_date:
            # Disattivare senza data vale come "da oggi".
            cleaned["end_date"] = today
        elif cleaned.get("is_active") and end_date and end_date < today:
            self.add_error(
                "end_date",
                "La data e' passata: togli la data per riattivare la "
                "persona, oppure disattivala.",
            )
        return cleaned

    def save(self, commit=True):
        person = super().save(commit=commit)
        self.moved_shifts = 0
        if commit and person.end_date:
            self.moved_shifts = services.end_employment(
                self.company, person, person.end_date
            )
        return person

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        # L'azienda si imposta qui, cosi' i controlli del modello
        # (limite del piano) la trovano durante la validazione.
        self.instance.company = company
        places = company.owner.locations.order_by("name", "id")
        if not plans.allows(company, "managers") or not places.exists():
            del self.fields["manages"]
        else:
            self.fields["manages"].queryset = places
            self.fields["manages"].required = False
            self.fields["manages"].label = "Preposto delle sedi"
            self.fields["manages"].widget.attrs["class"] = "form-check-input"
        if places.count() < 2:
            # Con una sede sola non c'e' niente da scegliere.
            del self.fields["locations"]
        else:
            self.fields["locations"].queryset = places
            self.fields["locations"].required = False
            self.fields["locations"].widget.attrs["class"] = (
                "form-check-input"
            )


class WeekdayCheckboxes(forms.CheckboxSelectMultiple):
    """Giorni della settimana come caselle in fila, non in colonna."""
    template_name = "scheduling/widgets/weekdays.html"


class ContractForm(AddCSSClassToFormFields, forms.ModelForm):
    rest_days = forms.MultipleChoiceField(
        label="Giorni di riposo",
        choices=[(str(number), name) for number, name in WEEKDAYS],
        widget=WeekdayCheckboxes,
        required=False,
        help_text=Contract._meta.get_field("rest_days").help_text,
    )

    class Meta:
        model = Contract
        fields = [
            "kind", "start_date", "end_date", "weekly_hours", "rest_days",
            "note",
        ]
        widgets = {
            "start_date": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {
            "end_date": "Vuota per un contratto senza scadenza. Obbligatoria "
                        "per una variazione.",
        }

    def __init__(self, *args, staff, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["weekly_hours"].required = True
        # Azienda e persona si impostano qui, cosi' i controlli del modello
        # (azienda, sovrapposizioni) le trovano durante la validazione.
        self.instance.staff = staff
        self.instance.company = staff.company
        self.initial["rest_days"] = [
            str(day) for day in sorted(self.instance.rest_day_set)
        ]
        # Caselle da spuntare, non campi di testo.
        self.fields["rest_days"].widget.attrs["class"] = "form-check-input"

    def clean_rest_days(self):
        days = sorted(int(day) for day in self.cleaned_data["rest_days"])
        return ",".join(str(day) for day in days)


class ShiftForm(AddCSSClassToFormFields, forms.Form):
    """Form del turno: giorno e orari locali; se la fine e' prima
    dell'inizio il turno finisce il giorno dopo (turno notturno)."""

    staff = forms.ModelChoiceField(
        queryset=StaffMember.objects.none(), label="Dipendente"
    )
    location = forms.ModelChoiceField(queryset=None, label="Sede")
    date = forms.DateField(
        label="Giorno",
        help_text=(
            f"Il giorno di lavoro va dalle {services.DAY_START_HOUR:02d}:00 "
            f"alle {services.DAY_START_HOUR:02d}:00 del giorno dopo: un "
            "turno che inizia prima di quell'ora conta come notte del giorno "
            "scelto."
        ),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    start_time = forms.TimeField(
        label="Inizio",
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
    )
    end_time = forms.TimeField(
        label="Fine",
        help_text="Se e' prima dell'inizio, il turno finisce il giorno dopo.",
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
    )
    break_minutes = forms.IntegerField(
        label="Pausa (minuti)", min_value=0, max_value=480,
        required=False, initial=0,
    )
    task = forms.ModelChoiceField(
        label="Mansione", queryset=Task.objects.none(), required=False,
        empty_label="Nessuna",
        help_text="Deve essere una mansione della sede scelta.",
    )
    job_title = forms.CharField(
        label="Dettaglio mansione", max_length=100, required=False
    )
    note = forms.CharField(label="Note", max_length=255, required=False)

    def __init__(self, *args, company, instance=None, locations=None,
                 people=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.instance = instance or WorkShift(company=company)

        # `people` e `locations` restringono la scelta (preposto).
        base = company.staff.all() if people is None else people
        people = base.filter(is_active=True)
        if instance is not None:
            people = base.filter(
                Q(is_active=True) | Q(pk=instance.staff_id)
            )
        self.fields["staff"].queryset = people

        self.fields["task"].queryset = Task.objects.filter(
            company=company, is_active=True
        ).select_related("location")
        self.fields["task"].label_from_instance = (
            lambda task: f"{task.name} ({task.location.name})"
        )

        locations = (
            company.owner.locations.all() if locations is None else locations
        )
        self.fields["location"].queryset = locations
        if locations.count() == 1:
            # Piano gratuito: una sola sede, niente da scegliere.
            self.fields["location"].initial = locations.first()
            self.fields["location"].widget = forms.HiddenInput()

        if instance is not None and instance.pk:
            start = instance.start_at.astimezone(company.tz)
            end = instance.end_at.astimezone(company.tz)
            self.initial.update({
                "staff": instance.staff_id,
                "location": instance.location_id,
                "date": services.business_day(
                    instance.start_at, company.tz
                ),
                "start_time": start.time().replace(second=0, microsecond=0),
                "end_time": end.time().replace(second=0, microsecond=0),
                "break_minutes": instance.break_minutes,
                "task": instance.task_id,
                "job_title": instance.job_title,
                "note": instance.note,
            })

    def clean(self):
        cleaned = super().clean()
        keys = ("staff", "location", "date", "start_time", "end_time")
        if not all(cleaned.get(key) for key in keys):
            return cleaned

        tz = self.company.tz
        day = cleaned["date"]
        start_time, end_time = cleaned["start_time"], cleaned["end_time"]
        # Prima dell'inizio del giorno di lavoro si e' gia' nella notte.
        if start_time < time(services.DAY_START_HOUR):
            day += timedelta(days=1)
        end_day = day if end_time > start_time else day + timedelta(days=1)

        shift = self.instance
        shift.company = self.company
        shift.staff = cleaned["staff"]
        shift.location = cleaned["location"]
        shift.start_at = datetime.combine(day, start_time, tzinfo=tz)
        shift.end_at = datetime.combine(end_day, end_time, tzinfo=tz)
        shift.break_minutes = cleaned.get("break_minutes") or 0
        shift.task = cleaned.get("task")
        shift.job_title = cleaned.get("job_title", "")
        shift.note = cleaned.get("note", "")

        try:
            shift.full_clean()
        except ValidationError as error:
            for message in error.messages:
                self.add_error(None, message)
        return cleaned

    def save(self):
        self.instance.save()
        return self.instance


class TimeOffForm(AddCSSClassToFormFields, forms.ModelForm):
    """Richiesta del dipendente: off, permesso, ferie o malattia."""

    end_date = forms.DateField(
        label="Al", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Se e' un solo giorno puo' restare vuoto.",
    )

    class Meta:
        model = TimeOffRequest
        fields = ["kind", "start_date", "end_date", "hours", "note"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, staff, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = today
        self.instance.staff = staff
        self.instance.company = staff.company

    def clean(self):
        data = super().clean()
        start = data.get("start_date")
        if start and not data.get("end_date"):
            data["end_date"] = start
        if data.get("end_date"):
            self.instance.end_date = data["end_date"]
        if (start and start < self.today
                and data.get("kind") != TimeOffRequest.SICK):
            self.add_error(
                "start_date", "La data e' gia' passata."
            )
        return data


class OwnerTimeOffForm(AddCSSClassToFormFields, forms.ModelForm):
    """Il titolare registra un'assenza per conto di un dipendente
    (per esempio una malattia non comunicata): vale subito, anche nel
    passato."""

    staff = forms.ModelChoiceField(
        label="Dipendente", queryset=StaffMember.objects.none()
    )
    end_date = forms.DateField(
        label="Al", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Se e' un solo giorno puo' restare vuoto.",
    )

    class Meta:
        model = TimeOffRequest
        fields = ["staff", "kind", "start_date", "end_date", "hours", "note"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, company, people=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.company = company
        base = company.staff.all() if people is None else people
        self.fields["staff"].queryset = base.filter(is_active=True)

    def clean(self):
        data = super().clean()
        start = data.get("start_date")
        if start and not data.get("end_date"):
            data["end_date"] = start
        if data.get("end_date"):
            self.instance.end_date = data["end_date"]
        return data


class LeaveBalanceForm(AddCSSClassToFormFields, forms.ModelForm):
    class Meta:
        model = LeaveBalance
        fields = ["vacation_days", "permission_hours"]


class TaskForm(AddCSSClassToFormFields, forms.ModelForm):
    """Mansione di una sede. La sede e' fissa: si sceglie solo quando
    si crea."""

    class Meta:
        model = Task
        fields = ["location", "name", "color", "is_active"]
        widgets = {"color": forms.TextInput(attrs={"type": "color"})}

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.instance.company = company
        self.fields["location"].queryset = company.owner.locations.all()
        self.fields["color"].widget.attrs["class"] = (
            "form-control form-control-color"
        )
        if self.instance.pk:
            self.fields["location"].disabled = True

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_color(self):
        color = self.cleaned_data["color"]
        if len(color) != 7 or not color.startswith("#"):
            raise ValidationError("Colore non valido.")
        try:
            int(color[1:], 16)
        except ValueError:
            raise ValidationError("Colore non valido.")
        return color.lower()

    def clean(self):
        cleaned = super().clean()
        location, name = cleaned.get("location"), cleaned.get("name")
        if location and name:
            same = Task.objects.filter(location=location, name__iexact=name)
            if self.instance.pk:
                same = same.exclude(pk=self.instance.pk)
            if same.exists():
                self.add_error(
                    "name", "Esiste gia' una mansione con questo nome."
                )
        return cleaned


class SwapForm(forms.Form):
    """Proposta di scambio o cessione. La validita' vera la controlla
    `swaps.create`; qui si scelgono solo i dati."""

    kind = forms.ChoiceField(
        label="Cosa vuoi fare", choices=ShiftSwap.KINDS,
        widget=forms.RadioSelect, initial=ShiftSwap.GIVE,
    )
    shift = forms.ModelChoiceField(
        label="Il mio turno", queryset=WorkShift.objects.none()
    )
    colleague = forms.ModelChoiceField(
        label="Collega", queryset=StaffMember.objects.none()
    )
    colleague_shift = forms.ModelChoiceField(
        label="Turno del collega", queryset=WorkShift.objects.none(),
        required=False,
    )
    message = forms.CharField(
        label="Messaggio (facoltativo)", max_length=255, required=False
    )

    def __init__(self, *args, company, person, shifts, colleagues, others,
                 **kwargs):
        super().__init__(*args, **kwargs)
        # `shifts` e `others` sono liste di turni gia' filtrate (solo giorni
        # confermati): qui servono come insiemi di scelte valide.
        shifts = WorkShift.objects.filter(pk__in=[x.pk for x in shifts])
        others = WorkShift.objects.filter(
            pk__in=[x.pk for x in others]
        ).select_related("staff", "task").order_by("start_at")
        self.fields["shift"].queryset = shifts
        self.fields["colleague"].queryset = StaffMember.objects.filter(
            pk__in=[c.pk for c in colleagues]
        )
        self.fields["colleague_shift"].queryset = others
        for name in ("shift", "colleague", "colleague_shift", "message"):
            self.fields[name].widget.attrs["class"] = (
                "form-select" if name != "message" else "form-control"
            )

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("kind") == ShiftSwap.SWAP
            and not cleaned.get("colleague_shift")
            and "colleague_shift" not in self.errors
        ):
            self.add_error(
                "colleague_shift", "Scegli il turno del collega da scambiare."
            )
        return cleaned


class CompanySettingsForm(AddCSSClassToFormFields, forms.ModelForm):
    """Impostazioni del titolare."""

    class Meta:
        model = Company
        fields = [
            "name", "staff_see_team", "two_locations_same_day",
            "email_staff_schedule", "email_staff_decisions",
            "clock_in_enabled",
            "rest_check", "rest_daily_hours", "rest_weekly_hours",
            "stats_sunday_streak", "stats_days_in_row",
            "stats_overtime_week", "stats_absence_min",
            "stats_absence_times",
        ]
        labels = {
            "name": "Nome dell'azienda",
            "staff_see_team": "I dipendenti vedono i turni dei colleghi",
            "two_locations_same_day":
                "Una persona puo' lavorare in due sedi lo stesso giorno",
            "email_staff_schedule":
                "Email ai dipendenti quando confermo gli orari",
            "email_staff_decisions":
                "Email ai dipendenti per le risposte a richieste e scambi",
            "clock_in_enabled": "Attiva le timbrature",
            "rest_check": "Avvisa se i riposi tra i turni sono troppo brevi",
            "rest_daily_hours":
                "Riposo minimo tra giorni di lavoro consecutivi (ore)",
            "rest_weekly_hours":
                "Riposo minimo con un solo giorno libero in mezzo (ore)",
            "stats_sunday_streak": "Domeniche di fila: avviso se oltre",
            "stats_days_in_row": "Giorni di fila senza riposo: avviso da",
            "stats_overtime_week":
                "Straordinario medio a settimana: avviso da (ore)",
            "stats_absence_min":
                "Malattia e off: avviso da almeno (richieste)",
            "stats_absence_times":
                "Malattia e off: e almeno (volte la media dei colleghi)",
        }
        help_texts = {
            "rest_daily_hours":
                "Di solito 11. Si conta dalla fine dell'ultimo turno di un "
                "giorno all'inizio del primo del giorno dopo.",
            "rest_weekly_hours":
                "Di solito 35. Con due o piu' giorni liberi non c'e' "
                "nessun controllo.",
            "staff_see_team":
                "Orari, mansioni e sede dei colleghi in sola lettura. Non "
                "si vedono ore di contratto, straordinari o motivi delle "
                "assenze.",
            "email_staff_schedule":
                "Gli avvisi in app ci sono sempre; qui si spegne solo "
                "l'email. Ogni dipendente puo' comunque disattivare le "
                "email dal proprio profilo.",
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("clock_in_enabled") and not plans.allows(
            self.instance, "clock_in"
        ):
            self.add_error(
                "clock_in_enabled",
                "Le timbrature sono incluse nei piani Pro e Business "
                "oppure si aggiungono come servizio a parte.",
            )
        daily = cleaned.get("rest_daily_hours")
        weekly = cleaned.get("rest_weekly_hours")
        if daily and weekly and weekly < daily:
            self.add_error(
                "rest_weekly_hours",
                "Deve essere almeno uguale al riposo tra giorni consecutivi.",
            )
        return cleaned

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if len(name) < 2:
            raise forms.ValidationError("Scrivi il nome dell'azienda.")
        return name
