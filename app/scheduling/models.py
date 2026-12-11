from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q

from .plans import DEFAULT_PLAN, limit

MAX_SHIFT_DURATION = timedelta(hours=16)

# Il "giorno di lavoro" va dalle 06:00 alle 06:00 del giorno dopo, cosi'
# un turno di chiusura alle 02:00 resta nel giorno in cui si e' aperto.
DAY_START_HOUR = 6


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
    """Persona che lavora per l'azienda. Non serve un account."""

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="staff"
    )
    first_name = models.CharField("nome", max_length=100)
    last_name = models.CharField("cognome", max_length=100, blank=True)
    email = models.EmailField("email", blank=True)
    job_title = models.CharField("mansione", max_length=100, blank=True)
    weekly_hours = models.DecimalField(
        "ore settimanali da contratto",
        max_digits=4,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(80)],
    )
    is_active = models.BooleanField("attivo", default=True)

    class Meta:
        ordering = ["first_name", "last_name", "id"]
        verbose_name = "dipendente"
        verbose_name_plural = "dipendenti"

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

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

        local_start = self.start_at.astimezone(self.company.tz)
        work_day = (local_start - timedelta(hours=DAY_START_HOUR)).date()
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


class ContractChange(models.Model):
    """Variazione temporanea delle ore settimanali di una persona.

    Vale dal giorno `start_date` al giorno `end_date` (inclusi); finita la
    variazione tornano le ore di base della scheda del dipendente. Per una
    stessa persona i periodi non si possono sovrapporre.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="contract_changes"
    )
    staff = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="contract_changes"
    )
    start_date = models.DateField("dal")
    end_date = models.DateField("al")
    weekly_hours = models.DecimalField(
        "ore settimanali",
        max_digits=4,
        decimal_places=1,
        validators=[MinValueValidator(0), MaxValueValidator(80)],
    )
    note = models.CharField("nota", max_length=200, blank=True)

    class Meta:
        ordering = ["start_date", "id"]
        verbose_name = "variazione contrattuale"
        verbose_name_plural = "variazioni contrattuali"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")),
                name="contractchange_end_not_before_start",
            ),
        ]

    def __str__(self):
        return (
            f"{self.staff}: {self.weekly_hours} h "
            f"dal {self.start_date:%d/%m/%Y} al {self.end_date:%d/%m/%Y}"
        )

    def clean(self):
        super().clean()
        if self.staff_id and self.staff.company_id != self.company_id:
            raise ValidationError("Il dipendente e' di un'altra azienda.")
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValidationError(
                    "La data di fine non puo' essere prima di quella "
                    "di inizio."
                )
            overlapping = ContractChange.objects.filter(
                staff_id=self.staff_id,
                start_date__lte=self.end_date,
                end_date__gte=self.start_date,
            ).exclude(pk=self.pk).first()
            if overlapping:
                raise ValidationError(
                    "Si sovrappone a un'altra variazione: dal "
                    f"{overlapping.start_date:%d/%m/%Y} al "
                    f"{overlapping.end_date:%d/%m/%Y}."
                )
