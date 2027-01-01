from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q

from .plans import DEFAULT_PLAN, limit

MAX_SHIFT_DURATION = timedelta(hours=16)

# Il "giorno di lavoro" va dalle 06:00 alle 06:00 del giorno dopo, cosi'
# un turno di chiusura alle 02:00 resta nel giorno in cui si e' aperto.
DAY_START_HOUR = 6

WEEKDAYS = [
    (0, "Lunedì"), (1, "Martedì"), (2, "Mercoledì"), (3, "Giovedì"),
    (4, "Venerdì"), (5, "Sabato"), (6, "Domenica"),
]
WEEKDAY_SHORT = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]


class Company(models.Model):
    """Azienda che usa il servizio. Per ora coincide con un Owner."""

    class Plan(models.TextChoices):
        FREE = "free", "Gratuito"
        PRO = "pro", "Pro"
        BUSINESS = "business", "Business"

    owner = models.OneToOneField(
        "core.Owner",
        on_delete=models.CASCADE,
        related_name="company",
    )
    name = models.CharField("nome", max_length=200)
    plan = models.CharField(
        max_length=20, choices=Plan.choices, default=DEFAULT_PLAN
    )
    timezone = models.CharField(max_length=50, default="Europe/Rome")
    staff_see_team = models.BooleanField(
        "i dipendenti vedono i turni dei colleghi", default=False
    )
    # Email ai dipendenti (gli avvisi in app ci sono sempre).
    email_staff_schedule = models.BooleanField(
        "email quando confermo gli orari", default=True
    )
    email_staff_decisions = models.BooleanField(
        "email per le risposte a richieste e scambi", default=True
    )
    # Riposi tra un turno e l'altro (avvisi in pianificazione e statistiche).
    rest_check = models.BooleanField(
        "avvisa se i riposi sono troppo brevi", default=True
    )
    rest_daily_hours = models.PositiveSmallIntegerField(
        "riposo tra giorni di lavoro consecutivi (ore)", default=11,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
    )
    rest_weekly_hours = models.PositiveSmallIntegerField(
        "riposo con un solo giorno libero in mezzo (ore)", default=35,
        validators=[MinValueValidator(1), MaxValueValidator(72)],
    )
    # Soglie degli avvisi nelle statistiche.
    stats_sunday_streak = models.PositiveSmallIntegerField(
        "domeniche di fila: avviso oltre", default=3,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    stats_days_in_row = models.PositiveSmallIntegerField(
        "giorni di fila senza riposo: avviso da", default=7,
        validators=[MinValueValidator(3), MaxValueValidator(14)],
    )
    stats_overtime_week = models.DecimalField(
        "straordinario medio a settimana: avviso da (ore)",
        max_digits=4, decimal_places=1, default=Decimal("4.0"),
        validators=[MinValueValidator(Decimal("0.5")),
                    MaxValueValidator(Decimal("40"))],
    )
    stats_absence_min = models.PositiveSmallIntegerField(
        "malattia e off: almeno questo numero di richieste", default=3,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
    )
    stats_absence_times = models.DecimalField(
        "malattia e off: volte la media dei colleghi",
        max_digits=3, decimal_places=1, default=Decimal("2.0"),
        validators=[MinValueValidator(Decimal("1.0")),
                    MaxValueValidator(Decimal("10"))],
    )
    two_locations_same_day = models.BooleanField(
        "una persona puo' lavorare in due sedi lo stesso giorno",
        default=False,
        help_text=(
            "Se e' spento, chi ha gia' un turno in una sede non puo' averne "
            "uno in un'altra sede nello stesso giorno."
        ),
    )
    plan_until = models.DateField(
        "piano valido fino al", null=True, blank=True,
        help_text=(
            "Prova o piano a tempo: dopo questa data si torna al gratuito. "
            "Vuoto = senza scadenza."
        ),
    )
    trial_used = models.BooleanField("prova gia' usata", default=False)
    clock_in_enabled = models.BooleanField(
        "timbrature attive", default=False,
        help_text="Interruttore del titolare: funziona solo se le timbrature "
                  "sono incluse nel piano o acquistate a parte.",
    )
    clock_in_extra = models.BooleanField(
        "servizio timbrature acquistato", default=False
    )
    deletion_requested_at = models.DateTimeField(
        "eliminazione richiesta il", null=True, blank=True, editable=False,
        help_text="Se impostata, l'account viene eliminato dopo il periodo "
                  "di ripensamento (7 giorni).",
    )
    plan_warned = models.PositiveSmallIntegerField(
        "avviso di scadenza inviato", default=0, editable=False,
        help_text="0 nessuno, 7 e 1 giorni prima, 99 gia' scaduto.",
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "azienda"
        verbose_name_plural = "aziende"

    def __str__(self):
        return self.name

    @property
    def tz(self):
        return ZoneInfo(self.timezone)


class StaffMember(models.Model):
    """Persona che lavora per l'azienda. L'account e' facoltativo."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="staff"
    )
    first_name = models.CharField("nome", max_length=100)
    last_name = models.CharField("cognome", max_length=100, blank=True)
    email = models.EmailField("email", blank=True)
    job_title = models.CharField("mansione", max_length=100, blank=True)
    is_active = models.BooleanField("attivo", default=True)
    locations = models.ManyToManyField(
        "core.Location", blank=True, related_name="staff_members",
        verbose_name="sedi",
        help_text=(
            "Le sedi in cui lavora. Nessuna spunta: tutte le sedi."
        ),
    )
    manages = models.ManyToManyField(
        "core.Location", blank=True, related_name="managers",
        verbose_name="pianifica le sedi",
        help_text=(
            "Preposto: puo' creare e modificare i turni, confermare gli "
            "orari e rispondere alle richieste dei dipendenti di queste "
            "sedi. Serve che abbia l'accesso."
        ),
    )
    email_notifications = models.BooleanField(
        "ricevi gli avvisi anche per email", default=True
    )
    # Ultimo giorno di lavoro (fine rapporto): fino a quel giorno gli orari
    # restano visibili e modificabili, dopo la persona non e' piu'
    # disponibile e lo storico resta consultabile.
    end_date = models.DateField(
        "ultimo giorno di lavoro", null=True, blank=True
    )
    # Accesso alla propria area: creato dal titolare con l'invito.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="staff_profile",
    )
    invited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["first_name", "last_name", "id"]
        verbose_name = "dipendente"
        verbose_name_plural = "dipendenti"

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def works_at(self, location):
        """True se e' abbinato alla sede (o a nessuna: allora a tutte)."""
        ids = {place.pk for place in self.locations.all()}
        return not ids or location.pk in ids

    def works_at_any(self, location_ids):
        """Abbinato ad almeno una delle sedi (o a nessuna: a tutte)."""
        ids = {place.pk for place in self.locations.all()}
        return not ids or bool(ids & set(location_ids))

    def employed_on(self, day):
        return self.end_date is None or day <= self.end_date

    def clean(self):
        # Il limite del piano conta solo quando si crea o si riattiva.
        if not (self.is_active and self.company_id):
            return
        if self.pk and StaffMember.objects.filter(
            pk=self.pk, is_active=True
        ).exists():
            return
        max_staff = limit(self.company, "max_staff")
        if max_staff is None:
            return
        active = StaffMember.objects.filter(
            company_id=self.company_id, is_active=True
        ).exclude(pk=self.pk).count()
        if active >= max_staff:
            raise ValidationError(
                "Hai raggiunto il limite di %(max)s dipendenti attivi "
                "del tuo piano.",
                params={"max": max_staff},
            )


TASK_COLORS = [
    "#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444",
    "#8b5cf6", "#ec4899", "#14b8a6", "#64748b",
]


class Task(models.Model):
    """Mansione di una sede (cucina, sala, formazione...).

    Ogni sede crea le sue. Si assegna a un blocco di lavoro nel planner.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="tasks"
    )
    location = models.ForeignKey(
        "core.Location", on_delete=models.CASCADE, related_name="tasks"
    )
    name = models.CharField("nome", max_length=60)
    color = models.CharField("colore", max_length=7, default=TASK_COLORS[0])
    is_active = models.BooleanField("attiva", default=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "mansione"
        verbose_name_plural = "mansioni"
        constraints = [
            models.UniqueConstraint(
                fields=["location", "name"], name="task_unique_per_location"
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if (
            self.company_id and self.location_id
            and self.location.owner_id != self.company.owner_id
        ):
            raise ValidationError("La sede non e' di questa azienda.")


class WorkShift(models.Model):
    """Un turno di lavoro di una persona, in una sede.

    Inizio e fine sono date e ore complete, quindi i turni notturni
    non richiedono casi speciali.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="shifts"
    )
    location = models.ForeignKey(
        "core.Location",
        on_delete=models.PROTECT,
        related_name="work_shifts",
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="shifts"
    )
    start_at = models.DateTimeField("inizio")
    end_at = models.DateTimeField("fine")
    break_minutes = models.PositiveSmallIntegerField(
        "pausa (minuti)", default=0
    )
    job_title = models.CharField("mansione", max_length=100, blank=True)
    task = models.ForeignKey(
        "scheduling.Task", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="shifts",
    )
    note = models.CharField("note", max_length=255, blank=True)

    class Meta:
        ordering = ["start_at", "id"]
        verbose_name = "turno"
        verbose_name_plural = "turni"
        indexes = [
            models.Index(fields=["staff", "start_at"]),
            models.Index(fields=["company", "start_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_at__gt=F("start_at")),
                name="workshift_end_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.staff} {self.start_at:%d/%m/%Y %H:%M}"

    @property
    def duration(self):
        return self.end_at - self.start_at

    @property
    def net_minutes(self):
        """Minuti lavorati, tolta la pausa."""
        return int(self.duration.total_seconds() // 60) - self.break_minutes

    @property
    def net_hours(self):
        """Ore lavorate, tolta la pausa."""
        seconds = int(self.duration.total_seconds())
        hours = Decimal(seconds) / Decimal(3600)
        hours -= Decimal(self.break_minutes) / Decimal(60)
        return hours.quantize(Decimal("0.01"))

    def clean(self):
        if not (self.start_at and self.end_at):
            return

        if self.end_at <= self.start_at:
            raise ValidationError("La fine deve essere dopo l'inizio.")
        if self.duration > MAX_SHIFT_DURATION:
            raise ValidationError("Un turno non puo' durare piu' di 16 ore.")
        if timedelta(minutes=self.break_minutes) >= self.duration:
            raise ValidationError("La pausa deve essere piu' corta del turno.")

        if not (self.company_id and self.staff_id and self.location_id):
            return

        if self.staff.company_id != self.company_id:
            raise ValidationError("Il dipendente non e' di questa azienda.")
        if self.location.owner_id != self.company.owner_id:
            raise ValidationError("La sede non e' di questa azienda.")
        if self.task_id and self.task.location_id != self.location_id:
            raise ValidationError(
                "La mansione non appartiene a questa sede."
            )

        local_start = self.start_at.astimezone(self.company.tz)
        work_day = (local_start - timedelta(hours=DAY_START_HOUR)).date()
        if not self.staff.employed_on(work_day):
            raise ValidationError(
                "%(name)s ha concluso il rapporto il %(day)s.",
                params={
                    "name": self.staff,
                    "day": f"{self.staff.end_date:%d/%m/%Y}",
                },
            )
        if DayOff.objects.filter(
            staff_id=self.staff_id, date=work_day
        ).exists():
            raise ValidationError(
                "%(name)s e' in off il %(day)s.",
                params={
                    "name": self.staff,
                    "day": f"{work_day:%d/%m/%Y}",
                },
            )

        self._check_location(work_day)

        # Sovrapposizione con altri turni della stessa persona, in
        # qualunque sede e anche a cavallo della mezzanotte.
        overlapping = WorkShift.objects.filter(
            staff_id=self.staff_id,
            start_at__lt=self.end_at,
            end_at__gt=self.start_at,
        ).exclude(pk=self.pk)
        if overlapping.exists():
            raise ValidationError(
                "Il dipendente ha gia' un turno che si sovrappone."
            )

    def _check_location(self, work_day):
        """Sede abbinata alla persona e, se serve, una sola sede al giorno."""
        old = (
            WorkShift.objects.filter(pk=self.pk)
            .values("staff_id", "location_id").first()
            if self.pk else None
        )
        unchanged = old == {
            "staff_id": self.staff_id, "location_id": self.location_id
        }
        if not unchanged and not self.staff.works_at(self.location):
            raise ValidationError(
                "%(name)s non e' abbinato alla sede %(place)s.",
                params={"name": self.staff, "place": self.location.name},
            )
        if self.company.two_locations_same_day:
            return
        from .services import day_bounds

        first, last = day_bounds(work_day, self.company.tz)
        elsewhere = (
            WorkShift.objects.filter(
                staff_id=self.staff_id, start_at__gte=first,
                start_at__lt=last,
            )
            .exclude(location_id=self.location_id).exclude(pk=self.pk)
            .select_related("location").first()
        )
        if elsewhere is not None:
            raise ValidationError(
                "%(name)s ha gia' un turno in %(place)s lo stesso giorno.",
                params={
                    "name": self.staff, "place": elsewhere.location.name,
                },
            )

    def save(self, *args, **kwargs):
        with transaction.atomic():
            # Blocca la persona, cosi' due salvataggi contemporanei non
            # superano insieme il controllo delle sovrapposizioni.
            StaffMember.objects.select_for_update().filter(
                pk=self.staff_id
            ).first()
            self.full_clean()
            super().save(*args, **kwargs)


class DayOff(models.Model):
    """Giorno di riposo di una persona (giorno di lavoro 06:00-06:00).

    Chi e' in off non compare nella pianificazione del giorno e non puo'
    avere turni quel giorno.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="days_off"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="days_off"
    )
    date = models.DateField("giorno")
    # Se nasce da una richiesta approvata: sparisce con lei.
    request = models.ForeignKey(
        "TimeOffRequest",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="days_off",
    )

    class Meta:
        ordering = ["date", "staff_id"]
        verbose_name = "giorno di off"
        verbose_name_plural = "giorni di off"
        constraints = [
            models.UniqueConstraint(
                fields=["staff", "date"], name="dayoff_unique_staff_date"
            ),
        ]

    def __str__(self):
        return f"{self.staff} off {self.date:%d/%m/%Y}"


class DayTemplate(models.Model):
    """Schema di un giorno: turni senza persona, da caricare e assegnare."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="day_templates"
    )
    name = models.CharField("nome", max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "template di giorno"
        verbose_name_plural = "template di giorno"
        constraints = [
            models.UniqueConstraint(
                fields=["company", "name"], name="daytemplate_unique_name"
            ),
        ]

    def __str__(self):
        return self.name


class TemplateSlot(models.Model):
    """Un turno del template. Gli orari sono minuti dalla mezzanotte del
    giorno (06:00 = 360; 02:00 del giorno dopo = 1560)."""

    template = models.ForeignKey(
        DayTemplate, on_delete=models.CASCADE, related_name="slots"
    )
    start_minute = models.PositiveSmallIntegerField()
    duration_minutes = models.PositiveSmallIntegerField()
    break_minutes = models.PositiveSmallIntegerField(default=0)
    job_title = models.CharField("mansione", max_length=100, blank=True)
    task = models.ForeignKey(
        "scheduling.Task", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering = ["start_minute", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gt=0),
                name="templateslot_positive_duration",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    break_minutes__lt=models.F("duration_minutes")
                ),
                name="templateslot_break_shorter_than_duration",
            ),
        ]


def parse_rest_days(value):
    """Giorni di riposo da testo ("5,6") a insieme di numeri (0 = lunedi')."""
    return {int(day) for day in value.split(",") if day != ""}


class Contract(models.Model):
    """Contratto di una persona, oppure variazione temporanea delle sue ore.

    Un contratto ha un inizio e, se a tempo, una fine. Una variazione
    sostituisce le ore settimanali del contratto per un periodo (inizio e
    fine obbligatori); finito il periodo tornano quelle del contratto.
    Per la stessa persona i contratti non si sovrappongono tra loro, e
    nemmeno le variazioni.
    """

    CONTRACT = "contract"
    VARIATION = "variation"
    KINDS = [(CONTRACT, "Contratto"), (VARIATION, "Variazione")]

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="contracts"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="contracts"
    )
    kind = models.CharField(
        "tipo", max_length=9, choices=KINDS, default=CONTRACT
    )
    start_date = models.DateField("dal")
    end_date = models.DateField("al", null=True, blank=True)
    weekly_hours = models.DecimalField(
        "ore settimanali",
        max_digits=4,
        decimal_places=1,
        validators=[MinValueValidator(0), MaxValueValidator(80)],
    )
    rest_days = models.CharField(
        "giorni di riposo",
        max_length=13,
        blank=True,
        help_text=(
            "Le ore lavorate in un giorno di riposo sono straordinari. I "
            "giorni non di riposo sono quelli lavorativi: dividono le ore "
            "settimanali per dare le ore di un giorno di assenza. In una "
            "variazione, se non indichi giorni valgono quelli del "
            "contratto."
        ),
    )
    note = models.CharField("nota", max_length=200, blank=True)

    class Meta:
        ordering = ["start_date", "id"]
        verbose_name = "contratto"
        verbose_name_plural = "contratti"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(end_date__isnull=True)
                    | models.Q(end_date__gte=models.F("start_date"))
                ),
                name="contract_end_not_before_start",
            ),
        ]

    def __str__(self):
        end = f"{self.end_date:%d/%m/%Y}" if self.end_date else "senza fine"
        return (
            f"{self.staff}: {self.weekly_hours} h "
            f"dal {self.start_date:%d/%m/%Y} al {end}"
        )

    @property
    def is_variation(self):
        return self.kind == self.VARIATION

    @property
    def rest_day_set(self):
        return parse_rest_days(self.rest_days)

    @property
    def rest_days_label(self):
        return ", ".join(WEEKDAY_SHORT[d] for d in sorted(self.rest_day_set))

    def daily_hours(self, rest=None):
        """Ore di un giorno lavorativo: ore settimanali / giorni lavorativi.

        E' quanto si conta per un giorno di malattia, ferie o permesso
        intero senza turni. `rest` sostituisce i giorni di riposo (per una
        variazione che usa quelli del contratto).
        """
        rest = self.rest_day_set if rest is None else rest
        return Decimal(self.weekly_hours) / max(1, 7 - len(rest))

    def covers(self, day):
        return self.start_date <= day and (
            self.end_date is None or day <= self.end_date
        )

    def clean(self):
        super().clean()
        if self.staff_id and self.staff.company_id != self.company_id:
            raise ValidationError("Il dipendente e' di un'altra azienda.")
        days = [d for d in self.rest_days.split(",") if d != ""]
        if (
            any(d not in {"0", "1", "2", "3", "4", "5", "6"} for d in days)
            or len(set(days)) != len(days)
        ):
            raise ValidationError("Giorni di riposo non validi.")
        if len(days) > 6:
            raise ValidationError(
                "Serve almeno un giorno lavorativo alla settimana."
            )
        if not self.start_date:
            return
        if self.is_variation and not self.end_date:
            raise ValidationError(
                "Una variazione ha bisogno della data di fine."
            )
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError(
                "La data di fine non puo' essere prima di quella di inizio."
            )
        others = Contract.objects.filter(
            staff_id=self.staff_id, kind=self.kind
        ).exclude(pk=self.pk)
        # Un contratto senza fine copre tutti i giorni dopo l'inizio.
        others = others.filter(
            models.Q(end_date__isnull=True)
            | models.Q(end_date__gte=self.start_date)
        )
        if self.end_date:
            others = others.filter(start_date__lte=self.end_date)
        overlapping = others.first()
        if overlapping:
            what = "variazione" if self.is_variation else "contratto"
            until = (
                f"al {overlapping.end_date:%d/%m/%Y}"
                if overlapping.end_date else "senza fine"
            )
            raise ValidationError(
                f"Si sovrappone a un altro {what}: dal "
                f"{overlapping.start_date:%d/%m/%Y} {until}."
            )


class TimeOffRequest(models.Model):
    """Richiesta di off, permesso, ferie o malattia di un dipendente."""

    OFF = "off"
    PERMISSION = "permission"
    VACATION = "vacation"
    SICK = "sick"
    KINDS = [
        (OFF, "Off"),
        (PERMISSION, "Permesso"),
        (VACATION, "Ferie"),
        (SICK, "Malattia"),
    ]
    KIND_LABELS = dict(KINDS)

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    STATUSES = [
        (PENDING, "In attesa"),
        (APPROVED, "Approvata"),
        (REJECTED, "Rifiutata"),
        (CANCELLED, "Annullata"),
    ]

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="time_off_requests"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="time_off_requests"
    )
    kind = models.CharField("tipo", max_length=12, choices=KINDS)
    start_date = models.DateField("dal")
    end_date = models.DateField("al")
    hours = models.DecimalField(
        "ore", max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.5")),
                    MaxValueValidator(Decimal("24"))],
        help_text=(
            "Solo per i permessi. Se lo lasci vuoto e' un giorno intero."
        ),
    )
    credit_hours = models.DecimalField(
        "ore conteggiate", max_digits=4, decimal_places=1, null=True,
        blank=True, editable=False,
        help_text=(
            "Permesso di un giorno intero: le ore contate all'approvazione "
            "(turni gia' programmati, altrimenti le ore del giorno)."
        ),
    )
    note = models.CharField("note", max_length=255, blank=True)
    status = models.CharField(
        "stato", max_length=10, choices=STATUSES, default=PENDING
    )
    decision_note = models.CharField(
        "risposta", max_length=255, blank=True
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "-id"]
        verbose_name = "richiesta"
        verbose_name_plural = "richieste"
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="timeoff_end_not_before_start",
            ),
        ]

    def __str__(self):
        return f"{self.staff}: {self.kind_label} {self.period}"

    @property
    def kind_label(self):
        return self.KIND_LABELS.get(self.kind, self.kind)

    @property
    def period(self):
        if self.start_date == self.end_date:
            return f"{self.start_date:%d/%m/%Y}"
        return f"{self.start_date:%d/%m/%Y}–{self.end_date:%d/%m/%Y}"

    @property
    def is_open(self):
        return self.status in (self.PENDING, self.APPROVED)

    @property
    def is_whole_day_permission(self):
        return self.kind == self.PERMISSION and not self.hours

    @property
    def removes_work(self):
        """Assenza che toglie il lavoro: la persona e' in off quel giorno."""
        return (
            self.kind in (self.OFF, self.VACATION, self.SICK)
            or self.is_whole_day_permission
        )

    @property
    def hours_label(self):
        if self.kind != self.PERMISSION:
            return ""
        if self.hours:
            return f"{float(self.hours):g} h"
        if self.credit_hours is not None:
            return f"giorno intero ({float(self.credit_hours):g} h)"
        return "giorno intero"

    def clean(self):
        if not (self.start_date and self.end_date):
            return
        if self.staff_id and self.company_id and (
            self.staff.company_id != self.company_id
        ):
            raise ValidationError(
                "La persona non appartiene a questa azienda."
            )
        if self.end_date < self.start_date:
            raise ValidationError(
                "La data di fine non puo' essere prima dell'inizio."
            )
        if (self.end_date - self.start_date).days > 365:
            raise ValidationError("Il periodo non puo' superare un anno.")
        if self.kind == self.PERMISSION:
            if self.start_date != self.end_date:
                raise ValidationError(
                    "Un permesso riguarda un solo giorno."
                )
        elif self.hours:
            raise ValidationError(
                "Le ore si indicano solo per i permessi."
            )
        if self.staff_id and self.status in (self.PENDING, self.APPROVED):
            clash = TimeOffRequest.objects.filter(
                staff_id=self.staff_id,
                status__in=(self.PENDING, self.APPROVED),
                start_date__lte=self.end_date,
                end_date__gte=self.start_date,
            ).exclude(pk=self.pk)
            if self.kind == self.PERMISSION:
                clash = clash.exclude(kind=self.PERMISSION)
            if clash.exists():
                raise ValidationError(
                    "Hai gia' una richiesta in questi giorni."
                )


class LeaveBalance(models.Model):
    """Totale annuale di ferie (giorni) e permessi (ore), a mano."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="leave_balances"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="leave_balances"
    )
    year = models.PositiveSmallIntegerField("anno")
    vacation_days = models.DecimalField(
        "ferie (giorni)", max_digits=5, decimal_places=1, default=0,
        validators=[MinValueValidator(0)],
    )
    permission_hours = models.DecimalField(
        "permessi (ore)", max_digits=5, decimal_places=1, default=0,
        validators=[MinValueValidator(0)],
    )

    class Meta:
        ordering = ["-year", "staff_id"]
        verbose_name = "saldo ferie e permessi"
        verbose_name_plural = "saldi ferie e permessi"
        constraints = [
            models.UniqueConstraint(
                fields=["staff", "year"], name="leavebalance_unique_year"
            ),
        ]

    def __str__(self):
        return f"{self.staff} {self.year}"


class ShiftToReassign(models.Model):
    """Turno cancellato perche' la persona e' in assenza: da riassegnare."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="shifts_to_reassign"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE,
        related_name="shifts_to_reassign",
    )
    location = models.ForeignKey(
        "core.Location", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )
    request = models.ForeignKey(
        TimeOffRequest, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="cancelled_shifts",
    )
    start_at = models.DateTimeField("inizio")
    end_at = models.DateTimeField("fine")
    break_minutes = models.PositiveSmallIntegerField(default=0)
    job_title = models.CharField(max_length=100, blank=True)
    task = models.ForeignKey(
        "scheduling.Task", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )
    created = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["start_at", "id"]
        verbose_name = "turno da riassegnare"
        verbose_name_plural = "turni da riassegnare"

    def __str__(self):
        return f"{self.staff}: {self.start_at:%d/%m/%Y %H:%M}"


class DayHours(models.Model):
    """Orario di apertura e chiusura scelto per una sede in un giorno.

    Serve solo a accorciare la timeline: senza, il giorno e' di 24 ore dalle
    06:00 alle 06:00. Le ore sono dalla mezzanotte del giorno: la chiusura
    oltre le 24 e' il giorno dopo (30 = 06:00).
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="day_hours"
    )
    location = models.ForeignKey(
        "core.Location", on_delete=models.CASCADE, related_name="+"
    )
    date = models.DateField("giorno")
    open_hour = models.PositiveSmallIntegerField("apertura")
    close_hour = models.PositiveSmallIntegerField("chiusura")

    class Meta:
        verbose_name = "orario del giorno"
        verbose_name_plural = "orari dei giorni"
        constraints = [
            models.UniqueConstraint(
                fields=["location", "date"], name="dayhours_unique_day"
            ),
            models.CheckConstraint(
                condition=Q(open_hour__gte=DAY_START_HOUR)
                & Q(close_hour__lte=DAY_START_HOUR + 24)
                & Q(close_hour__gt=F("open_hour")),
                name="dayhours_valid_range",
            ),
        ]

    def __str__(self):
        return f"{self.date} {self.open_hour}-{self.close_hour}"

    def clean(self):
        first, last = DAY_START_HOUR, DAY_START_HOUR + 24
        if self.location_id and self.company_id and (
            self.location.owner_id != self.company.owner_id
        ):
            raise ValidationError("La sede non appartiene a questa azienda.")
        if self.open_hour is None or self.close_hour is None:
            return
        if not first <= self.open_hour < last:
            raise ValidationError("L'apertura deve essere tra le 06 e le 05.")
        if not first < self.close_hour <= last:
            raise ValidationError("La chiusura deve essere tra le 07 e le 06.")
        if self.close_hour <= self.open_hour:
            raise ValidationError("La chiusura deve essere dopo l'apertura.")


class Notification(models.Model):
    """Avviso per una persona: compare nella campanella e per email."""

    URGENT = "urgent"
    REQUEST = "request"
    DECISION = "decision"
    SCHEDULE = "schedule"
    KINDS = [
        (URGENT, "Urgente"),
        (REQUEST, "Richiesta"),
        (DECISION, "Risposta"),
        (SCHEDULE, "Orari"),
    ]

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="notifications"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="scheduling_notifications",
    )
    kind = models.CharField(max_length=10, choices=KINDS)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    url = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created", "-id"]
        indexes = [models.Index(fields=["user", "read_at"])]
        verbose_name = "notifica"
        verbose_name_plural = "notifiche"

    def __str__(self):
        return self.title

    @property
    def is_unread(self):
        return self.read_at is None


class ShiftSwap(models.Model):
    """Proposta di scambio o cessione di un turno tra due colleghi.

    Il collega deve accettare, poi decide il titolare: i turni cambiano
    persona solo con la sua approvazione.
    """

    GIVE = "give"
    SWAP = "swap"
    KINDS = [(GIVE, "Cessione del turno"), (SWAP, "Scambio di turni")]

    WAITING_COLLEAGUE = "waiting_colleague"
    WAITING_OWNER = "waiting_owner"
    APPROVED = "approved"
    DECLINED = "declined"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    STATUSES = [
        (WAITING_COLLEAGUE, "In attesa del collega"),
        (WAITING_OWNER, "In attesa del titolare"),
        (APPROVED, "Approvato"),
        (DECLINED, "Rifiutato dal collega"),
        (REJECTED, "Rifiutato dal titolare"),
        (CANCELLED, "Annullato"),
    ]
    OPEN = (WAITING_COLLEAGUE, WAITING_OWNER)

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="shift_swaps"
    )
    requester = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="swaps_sent"
    )
    colleague = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="swaps_received"
    )
    kind = models.CharField(max_length=4, choices=KINDS)
    shift = models.ForeignKey(
        WorkShift, on_delete=models.CASCADE, related_name="swaps_offered"
    )
    colleague_shift = models.ForeignKey(
        WorkShift, null=True, blank=True, on_delete=models.CASCADE,
        related_name="swaps_requested",
    )
    status = models.CharField(
        max_length=20, choices=STATUSES, default=WAITING_COLLEAGUE
    )
    message = models.CharField("messaggio", max_length=255, blank=True)
    decision_note = models.CharField(max_length=255, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created", "-id"]
        verbose_name = "scambio turno"
        verbose_name_plural = "scambi turno"

    def __str__(self):
        return f"{self.requester} -> {self.colleague} ({self.kind})"

    @property
    def is_open(self):
        return self.status in self.OPEN


class DayConfirmation(models.Model):
    """Giorno di una sede con gli orari confermati.

    I dipendenti vedono i turni di un giorno solo quando e' confermato;
    finche' non lo e' (o se viene riaperto) per loro non esistono.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="confirmations"
    )
    location = models.ForeignKey(
        "core.Location", on_delete=models.CASCADE,
        related_name="confirmations",
    )
    date = models.DateField("giorno")
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "giorno confermato"
        verbose_name_plural = "giorni confermati"
        constraints = [
            models.UniqueConstraint(
                fields=["location", "date"], name="unique_confirmation_day"
            )
        ]

    def __str__(self):
        return f"{self.location} {self.date}"


class ScheduleLog(models.Model):
    """Registro di chi conferma o riapre la pianificazione."""

    CONFIRM = "confirm"
    REOPEN = "reopen"
    ACTIONS = [(CONFIRM, "Confermata"), (REOPEN, "Riaperta")]

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="schedule_logs"
    )
    location = models.ForeignKey(
        "core.Location", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    location_name = models.CharField(max_length=200, blank=True)
    date = models.DateField("giorno")
    action = models.CharField(max_length=10, choices=ACTIONS)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    user_label = models.CharField(max_length=254, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "registro pianificazione"
        verbose_name_plural = "registro pianificazione"
        ordering = ["-created", "-id"]

    def __str__(self):
        return f"{self.get_action_display()} {self.date}"


class ConsultantAccess(models.Model):
    """Consulente del lavoro abilitato dal titolare: vede le ore del mese
    dell'azienda (solo lettura) e le scarica. Un consulente puo' seguire
    piu' aziende; il titolare lo revoca quando vuole."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE,
        related_name="consultant_accesses",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="consultant_accesses",
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "user"], name="uniq_consultant_company"),
        ]
        ordering = ["created"]
        verbose_name = "accesso consulente"
        verbose_name_plural = "accessi consulenti"

    def __str__(self):
        return f"{self.user} per {self.company}"
