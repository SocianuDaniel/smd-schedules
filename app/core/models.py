from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin
)
from django.contrib.auth import get_user_model
from django_countries.fields import CountryField
from django.utils.translation import gettext_lazy as _
from django_countries import Countries
from localflavor.it import it_region, it_province
from phonenumber_field.modelfields import PhoneNumberField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.core.exceptions import ValidationError
from django .db.models import Q
from django.utils.text import slugify

from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.db import models, transaction


class Regione(models.Model):
    codice_istat = models.PositiveIntegerField(unique=True)
    codice_ripartizione_geografica = models.PositiveIntegerField(null=True, blank=True)
    ripartizione_geografica = models.CharField(max_length=50, blank=True, null=True)
    nome = models.CharField(max_length=100)
    codice_nuts1_2021 = models.CharField(max_length=10, blank=True, null=True)
    codice_nuts2_2021 = models.CharField(max_length=10, blank=True, null=True)
    codice_nuts1_2024 = models.CharField(max_length=10, blank=True, null=True)
    codice_nuts2_2024 = models.CharField(max_length=10, blank=True, null=True)

    class Meta:
        ordering = ["nome"]
        verbose_name = "Regione"
        verbose_name_plural = "Regioni"

    def __str__(self):
        return self.nome


class Provincia(models.Model):
    TIPOLOGIE = (
        (1, "Provincia"),
        (2, "Città metropolitana"),
        (3, "Libero consorzio / altra unità statistica"),
    )

    codice_istat = models.PositiveIntegerField(unique=True)
    codice_storico = models.PositiveIntegerField(null=True, blank=True)
    nome = models.CharField(max_length=150)
    tipologia = models.PositiveSmallIntegerField(null=True, blank=True, choices=TIPOLOGIE)
    sigla_automobilistica = models.CharField(max_length=4, blank=True, null=True)
    regione = models.ForeignKey(Regione, on_delete=models.PROTECT, related_name="province")
    codice_nuts3_2021 = models.CharField(max_length=10, blank=True, null=True)
    codice_nuts3_2024 = models.CharField(max_length=10, blank=True, null=True)

    class Meta:
        ordering = ["nome"]
        verbose_name = "Provincia"
        verbose_name_plural = "Province"

    def __str__(self):
        return self.nome


class Comune(models.Model):
    codice_istat = models.PositiveIntegerField(unique=True)
    progressivo_comune = models.PositiveIntegerField(null=True, blank=True)

    denominazione = models.CharField(max_length=150)
    denominazione_italiana = models.CharField(max_length=150, blank=True, null=True)
    denominazione_altra_lingua = models.CharField(max_length=150, blank=True, null=True)

    codice_catastale = models.CharField(max_length=10, blank=True, null=True)
    capoluogo = models.BooleanField(default=False)

    codice_numerico = models.PositiveIntegerField(null=True, blank=True)
    codice_numerico_107_2017_2025 = models.PositiveIntegerField(null=True, blank=True)
    codice_numerico_110_2010_2016 = models.PositiveIntegerField(null=True, blank=True)
    codice_numerico_107_2006_2009 = models.PositiveIntegerField(null=True, blank=True)
    codice_numerico_103_1995_2005 = models.PositiveIntegerField(null=True, blank=True)

    regione = models.ForeignKey(Regione, on_delete=models.PROTECT, related_name="comuni")
    provincia = models.ForeignKey(Provincia, on_delete=models.PROTECT, related_name="comuni")

    class Meta:
        ordering = ["denominazione"]
        verbose_name = "Comune"
        verbose_name_plural = "Comuni"

    def __str__(self):
        return self.denominazione

class ComuneCap(models.Model):
    """Modello per comune e cap """
    comune = models.ForeignKey(Comune, on_delete=models.CASCADE, related_name='caps')
    cap = models.CharField(max_length=5)

    class Meta:
        unique_together = ('comune', 'cap')

    def __str__(self):
        return f"{self.comune.denominazione} - {self.cap}"


# class Indirizzo(models.Model):
#     comune_cap = models.ForeignKey(
#         ComuneCap,
#         on_delete=models.PROTECT,
#         related_name="indirizzi"
#     )
#     via = models.CharField(max_length=255, blank=True, null=True)
#     civico = models.CharField(max_length=20, blank=True, null=True)
#
#     @property
#     def comune(self):
#         return self.comune_cap.comune
#
#     @property
#     def provincia(self):
#         return self.comune_cap.comune.provincia
#
#     @property
#     def regione(self):
#         return self.comune_cap.comune.regione
#
#     @property
#     def cap(self):
#         return self.comune_cap.cap
#
#     def __str__(self):
#         return f"{self.via or ''} {self.civico or ''} -  {self.comune} {self.cap} ({self.provincia.sigla_automobilistica})"



class LimitCountries(Countries):

    only = [
        "IT",
    ]


class UserManager(BaseUserManager):
    """Manager for users"""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('User must provide an email ....')
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)

        return user

    def create_superuser(self, email, password):
        """create superusers """
        user = self.create_user(email, password)
        user.is_staff = True
        user.is_active = True
        user.is_superuser = True
        user.save(using=self._db)

        return user


class User(AbstractBaseUser, PermissionsMixin):
    """User in the System"""
    email = models.EmailField(max_length=255, unique=True)
    company_name = models.CharField(
        _('Organisation'),
        max_length=250, blank=True
    )
    first_name = models.CharField(
        _('First Name'), max_length=200, blank=True)
    last_name = models.CharField(
        _('Last Name'),
        max_length=200,
        blank=True
    )
    street_name = models.CharField(
        verbose_name=_("street name"),
        max_length=250, blank=True
    )
    street_number = models.CharField(
        verbose_name=_("street number"),
        max_length=20,
        blank=True
    )
    comune_cap = models.ForeignKey(
        ComuneCap,
        on_delete=models.PROTECT,
        related_name="indirizzi",
        blank=True, null=True
    )
    # city = models.CharField(
    #     verbose_name=_("city name"),
    #     max_length=200,
    #     blank=True
    # )
    #
    # province_name = models.CharField(
    #     verbose_name=_("province name"),
    #     max_length=250,
    #     blank=True,
    #     choices=it_province.PROVINCE_CHOICES)
    # region_name = models.CharField(
    #     verbose_name=_("region name"),
    #     max_length=250,
    #     blank=True,
    #     choices=it_region.REGION_CHOICES
    # )

    country_name = CountryField(countries=LimitCountries, default='IT')
    social_security_number = models.CharField(
        verbose_name=_("social security number"),
        max_length=20,
        blank=True
    )
    vat_number = models.CharField(
        verbose_name=_('vat number'),
        max_length=20,
        blank=True
    )
    legal_mail = models.EmailField(blank=True)
    billing_code = models.CharField(
        verbose_name=_("billing code"),
        max_length=10,
        blank=True
    )
    mobile_phone = PhoneNumberField(
        verbose_name=_('mobile'),
        region='IT',
        blank=True
    )
    phone = PhoneNumberField(
        verbose_name=_(' phone'),
        region='IT',
        blank=True
    )

    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=False)

    created = models.DateTimeField(_('creation on'), auto_now_add=True)
    updated = models.DateTimeField(_('last updated on'), auto_now=True)

    objects = UserManager()
    USERNAME_FIELD = 'email'

    def completion_percentage(self):

        single_fields = [
            'company_name', 'first_name', 'last_name', 'street_name',
            'street_number',
            'comune_cap', 'country_name',
            'social_security_number', 'vat_number', 'billing_code'
        ]

        total = len(single_fields) + 2

        filled = sum(1 for field in single_fields
                     if getattr(self, field) and
                     str(getattr(self, field)).strip()
                     )

        if (self.email and str(self.email).strip()) or \
                (self.legal_mail and str(self.legal_mail).strip()):
            filled += 1

        if (self.mobile_phone and str(self.mobile_phone).strip()) or \
                (self.phone and str(self.phone).strip()):
            filled += 1

        percentage = (filled / total) * 100 if total > 0 else 0
        return round(percentage, 2)
    def comune(self):
        comune = None
        if self.comune_cap: comune=self.comune_cap.comune
        return comune


    @property
    def provincia(self):
        provincia =None
        if self.comune_cap:
            provincia = self.comune_cap.comune.provincia
        return provincia

    @property
    def regione(self):
        regione = None
        if self.comune_cap : regione=self.comune_cap.comune.regione
        return regione

    @property
    def cap(self):
        cap = None
        if self.comune_cap : cap=self.comune_cap.cap
        return cap

    def get_full_name(self):
        name = f'{self.first_name} {self.last_name}'.strip()
        return name if len(name) else self.get_username()

    @property
    def display_name(self):
        """Nome da mostrare agli altri: ragione sociale, oppure nome e
        cognome (persone fisiche); l'email solo se non c'e' altro."""
        return (
            self.company_name.strip()
            or f'{self.first_name} {self.last_name}'.strip()
            or self.email
        )

    def get_short_name(self):
        name = ""
        if self.first_name:
            name = f'{self.first_name[0]}.{self.first_name}'
        return name if len(name) else self.get_username()

    def __str__(self):
        return self.company_name \
            if self.company_name else self.get_full_name()


class Owner(models.Model):
    """class for owner model"""
    user = models.OneToOneField(get_user_model(), on_delete=models.CASCADE)

    def __str__(self):
        return self.user.__str__()

    def clean(self):
        if self.user.is_superuser:
            raise ValidationError(
                _('Owner cant be a superuser')
            )

        if Employee.objects.filter(user=self.user).exists():
            raise ValidationError(_("The owner can't be an Employee"))


class Contract(models.Model):
    """class for defining week hours contract"""
    owner = models.ForeignKey(
        Owner,
        related_name='owner_contracts',
        on_delete=models.CASCADE
    )
    weekHours = models.PositiveSmallIntegerField(
        _('week hours'),
        validators=[MinValueValidator(1), MaxValueValidator(40)]
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'weekHours'],
                name=_('week_hours_unique_by_owner')
            )

        ]

    def __str__(self):
        return f'{self.owner}-{self.weekHours}-{_("week hours contract")}'


class EventTheme(models.Model):
    name = models.CharField(
        max_length=120,
        unique=True,
        verbose_name=_("theme name"),
    )
    slug = models.SlugField(
        max_length=140,
        unique=True,
        blank=True,
    )
    description = models.TextField(
        blank=True,
        verbose_name=_("description"),
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name=_("active"),
    )

    images = GenericRelation(
        "MediaImage",
        related_query_name="event_themes",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = _("event theme")
        verbose_name_plural = _("event themes")

    def __str__(self):
        return self.name

    def _generate_unique_slug(self):
        base_slug = slugify(self.name)[:130] or "theme"
        slug = base_slug
        counter = 1

        while EventTheme.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            suffix = f"-{counter}"
            slug = f"{base_slug[:140 - len(suffix)]}{suffix}"
            counter += 1

        return slug

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
        super().save(*args, **kwargs)


class LocationQuerySet(models.QuerySet):
    def with_owner(self):
        return self.select_related("owner")

    def visible_in_home(self):
        return self.filter(show_in_search_home=True)

    def by_owner(self, owner):
        return self.filter(owner=owner)


class Location(models.Model):
    owner = models.ForeignKey(
        "Owner",
        related_name="locations",
        on_delete=models.CASCADE,
    )
    name = models.CharField(
        _("location name"),
        max_length=250,
        db_index=True,
    )
    city = models.CharField(
        verbose_name=_("city name"),
        max_length=200,
        blank=True,
        db_index=True,
    )
    province_name = models.CharField(
        verbose_name=_("province name"),
        max_length=250,
        blank=True,
        choices=it_province.PROVINCE_CHOICES,
        db_index=True,
    )
    region_name = models.CharField(
        verbose_name=_("region name"),
        max_length=250,
        blank=True,
        choices=it_region.REGION_CHOICES,
        db_index=True,
    )
    country_name = CountryField(
        countries=LimitCountries,
        default="IT",
    )
    email = models.EmailField(
        max_length=255,
        blank=True,
    )
    phone = PhoneNumberField(
        verbose_name=_("phone"),
        region="IT",
        blank=True,
    )
    description = models.TextField(blank=True)
    show_in_search_home = models.BooleanField(
        default=True,
        verbose_name=_("show in main page search"),
        db_index=True,
    )
    slug = models.SlugField(
        max_length=250,
        unique=True,
        blank=True,
        db_index=True,
    )

    images = GenericRelation(
        "MediaImage",
        related_query_name="locations",
    )

    objects = LocationQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("location")
        verbose_name_plural = _("locations")
        indexes = [
            models.Index(fields=["show_in_search_home", "region_name"]),
            models.Index(fields=["show_in_search_home", "province_name"]),
            models.Index(fields=["show_in_search_home", "city"]),
            models.Index(fields=["owner", "slug"]),
        ]

    def __str__(self):
        return self.name

    @property
    def owner_user(self):
        return getattr(self.owner, "user", None)

    def clean(self):
        errors = {}

        if not self.name or not self.name.strip():
            errors["name"] = _("Location name is required.")

        if self.city:
            self.city = self.city.strip()

        if self.email:
            self.email = self.email.strip().lower()

        if self.slug:
            self.slug = slugify(self.slug)

        if self.show_in_search_home:
            if not self.city:
                errors["city"] = _("City is required if the location must appear in homepage search.")
            if not self.province_name:
                errors["province_name"] = _("Province is required if the location must appear in homepage search.")
            if not self.region_name:
                errors["region_name"] = _("Region is required if the location must appear in homepage search.")

        if errors:
            raise ValidationError(errors)

    def _generate_unique_slug(self):
        base_slug = slugify(self.name)[:240] or "location"
        slug = base_slug
        counter = 1

        while Location.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            suffix = f"-{counter}"
            slug = f"{base_slug[:250 - len(suffix)]}{suffix}"
            counter += 1

        return slug

    def save(self, *args, **kwargs):
        self.full_clean()

        if not self.slug:
            self.slug = self._generate_unique_slug()

        super().save(*args, **kwargs)

    @property
    def cover_image(self):
        return self.images.filter(
            purpose=MediaImage.Purpose.COVER,
            is_active=True
        ).first()

    @property
    def gallery_images(self):
        return self.images.filter(
            purpose=MediaImage.Purpose.GALLERY,
            is_active=True
        )


class MediaImage(models.Model):
    class Purpose(models.TextChoices):
        GALLERY = "gallery", _("Gallery")
        COVER = "cover", _("Cover")
        DESCRIPTION = "description", _("Description content")

    title = models.CharField(
        max_length=200,
        blank=True,
        verbose_name=_("title"),
    )
    image = models.ImageField(
        upload_to="locations-events/",
        verbose_name=_("image"),
    )
    alt_text = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("alt text"),
    )
    purpose = models.CharField(
        max_length=20,
        choices=Purpose.choices,
        default=Purpose.GALLERY,
        verbose_name=_("purpose"),
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        verbose_name=_("sort order"),
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name=_("active"),
    )

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
    )
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = _("media image")
        verbose_name_plural = _("media images")
        indexes = [
            models.Index(fields=["content_type", "object_id"]),
        ]

    def __str__(self):
        return self.title or f"Image #{self.pk}"


class Employee(models.Model):
    """class for employee mode"""
    owner = models.ForeignKey(
        Owner,
        related_name='employee_owner',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    user = models.OneToOneField(get_user_model(), on_delete=models.CASCADE)
    contract = models.ForeignKey(
        Contract,
        related_name='employee_contract',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    startDate = models.DateField(_('activity start date'))
    endDate = models.DateField(_('activity end date'), null=True, blank=True)

    def short(self):
        return self.user.get_short_name()

    def __str__(self):
        return self.user.__str__()


class Task(models.Model):
    """class for shift  task"""
    owner = models.ForeignKey(
        Owner,
        related_name='owner_tasks',
        on_delete=models.CASCADE

    )
    name = models.CharField(_('task name'), max_length=250, blank=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'name'],
                name=_('unique_task_by_owner')
            )

        ]

    def __str__(self):
        return self.name


class Schedule(models.Model):
    owner = models.ForeignKey(
        Owner, related_name='daly_schedule',
        on_delete=models.CASCADE
    )
    date = models.DateField(_('schedule date'))
    start = models.DateTimeField(_('activity datetime start'))
    end = models.DateTimeField(_('activity datetime end'))

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'date'],
                name='unique_schedule_by_owner'
            )
        ]

    def __str__(self):
        return f'{self.owner} schedule for {self.date}'

    def clean(self):
        if self.start.date() != self.date:
            raise ValidationError(_('start datetime must greater or equal '))
        if self.end <= self.start:
            raise ValidationError(
                _('end activity must be greater then the start datetime')
            )


class Shift(models.Model):
    """models for shift """
    schedule = models.ForeignKey(
        Schedule,
        related_name='daily_shift',
        on_delete=models.CASCADE,
    )
    employee = models.ForeignKey(
        Employee,
        related_name='employee_shift',
        on_delete=models.CASCADE
    )
    shift_date = models.DateField(
        _('shift_date')
    )
    start_time = models.DateTimeField(
        _('shift_start_time')
    )
    end_time = models.DateTimeField(
        _('shift end time')
    )
    task = models.ForeignKey(
        Task,
        related_name='shift_task',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    class Meta:
        indexes = [
            models.Index(fields=['employee', 'shift_date']),
            models.Index(fields=['schedule', 'start_time'])
        ]

    def __str__(self):
        return f'' \
               f'[{self.employee}]-' \
               f'{self.shift_date}' \
               f'[{self.start_time: %H:%M}-{self.end_time: %H:%M}]' \
               f'-[{self.task}]'

    def clean(self):
        if self.employee.endDate and \
                self.schedule.date > self.employee.endDate:
            raise ValidationError(_('employee’s contract has ended '))
        if self.shift_date != self.schedule.date:
            raise ValidationError(_('Shift date must match schedule date'))
        if self.start_time >= self.end_time:
            raise ValidationError(
                _('the shift must end after the start time')
            )
        overlapping_shifts = Shift.objects.filter(
            employee=self.employee,
            shift_date=self.shift_date,
        ).filter(
            Q(start_time__lt=self.end_time) & Q(end_time__gt=self.start_time)
        )
        if self.pk:
            overlapping_shifts = overlapping_shifts.exclude(pk=self.pk)
        if overlapping_shifts.exists():
            raise ValidationError(
                _(
                    'already has a shift that overlaps with this period.'
                )
            )

        if self.schedule.owner != self.employee.owner:
            raise ValidationError(
                _('Schedule and Employee mut have the same owner')
            )
        if not (
                self.schedule.start <= self.start_time <
                self.end_time <= self.schedule.end):
            raise ValidationError(
                _('Shift times must fall within the schedule boundaries')
            )

        super().clean()

    def save(self, *args, **kwargs):
        # self.full_clean()
        super().save(*args, **kwargs)
