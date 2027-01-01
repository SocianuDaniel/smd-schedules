from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model

from core.models import Location, Owner
from scheduling import services
from scheduling.models import Contract, StaffMember, WorkShift

ROME = ZoneInfo("Europe/Rome")
PASSWORD = "pass12345"


def fill_profile(user, phone="+393331234567"):
    """Profilo completo: serve per avviare la prova Pro."""
    user.mobile_phone = phone
    user.save()
    return user


def make_company(email="a@example.com", name="Azienda A", plan=None):
    user = get_user_model().objects.create_user(
        email=email, password=PASSWORD, company_name=name, is_active=True
    )
    Owner.objects.create(user=user)
    company = services.get_or_create_company(user)
    if plan:
        company.plan = plan
        company.save()
    return user, company


def make_staff(company, name="Mario", weekly_hours=None, rest_days="",
               start=date(2000, 1, 1), **kwargs):
    """Dipendente; con `weekly_hours` ha anche un contratto senza fine."""
    person = StaffMember.objects.create(
        company=company, first_name=name, **kwargs
    )
    if weekly_hours is not None:
        make_contract(company, person, weekly_hours, start=start,
                      rest_days=rest_days)
    return person


def make_contract(company, person, weekly_hours, start=date(2000, 1, 1),
                  end=None, kind=Contract.CONTRACT, rest_days="", note=""):
    return Contract.objects.create(
        company=company, staff=person, kind=kind, start_date=start,
        end_date=end, weekly_hours=weekly_hours, rest_days=rest_days,
        note=note,
    )


def add_location(company, name="Seconda sede"):
    return Location.objects.create(
        owner=company.owner, name=name, show_in_search_home=False
    )


def dt(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ROME)


def make_shift(company, staff, start, end, location=None, confirm=True,
               **kwargs):
    """Turno di prova. Di norma il giorno risulta gia' confermato (cosi' i
    dipendenti lo vedono); con `confirm=False` resta in bozza."""
    from scheduling.models import DayConfirmation

    location = location or company.owner.locations.first()
    shift = WorkShift.objects.create(
        company=company, staff=staff, location=location,
        start_at=start, end_at=end, **kwargs
    )
    if confirm:
        DayConfirmation.objects.get_or_create(
            company=company, location=location,
            date=services.business_day(start, company.tz),
        )
    return shift
