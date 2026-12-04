from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model

from core.models import Location, Owner
from scheduling import services
from scheduling.models import StaffMember, WorkShift

ROME = ZoneInfo("Europe/Rome")
PASSWORD = "pass12345"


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


def make_staff(company, name="Mario", **kwargs):
    return StaffMember.objects.create(
        company=company, first_name=name, **kwargs
    )


def add_location(company, name="Seconda sede"):
    return Location.objects.create(
        owner=company.owner, name=name, show_in_search_home=False
    )


def dt(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ROME)


def make_shift(company, staff, start, end, location=None, **kwargs):
    location = location or company.owner.locations.first()
    return WorkShift.objects.create(
        company=company, staff=staff, location=location,
        start_at=start, end_at=end, **kwargs
    )
