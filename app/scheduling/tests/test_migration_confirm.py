from datetime import date, datetime

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from zoneinfo import ZoneInfo


class ExistingDaysAreConfirmedTests(TransactionTestCase):
    """0016: i giorni che hanno gia' dei turni risultano confermati."""

    before = [("scheduling", "0015_company_staff_see_team")]
    after = [("scheduling", "0016_confirmations")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_days_with_shifts_are_confirmed(self):
        old = self.migrate(self.before)
        user_model = old.get_model(*settings.AUTH_USER_MODEL.split("."))
        user = user_model.objects.create(email="m@example.com")
        owner = old.get_model("core", "Owner").objects.create(user=user)
        location = old.get_model("core", "Location").objects.create(
            owner=owner, name="Sede", show_in_search_home=False)
        company = old.get_model("scheduling", "Company").objects.create(
            owner=owner, name="Azienda")
        person = old.get_model("scheduling", "StaffMember").objects.create(
            company=company, first_name="Anna")
        rome = ZoneInfo("Europe/Rome")
        shift = old.get_model("scheduling", "WorkShift")
        # 01:00 di martedi' 8/12 appartiene al giorno di lavoro di lunedi' 7
        for start, end in [
            (datetime(2026, 12, 7, 9, tzinfo=rome),
             datetime(2026, 12, 7, 12, tzinfo=rome)),
            (datetime(2026, 12, 8, 1, tzinfo=rome),
             datetime(2026, 12, 8, 3, tzinfo=rome)),
            (datetime(2026, 12, 9, 9, tzinfo=rome),
             datetime(2026, 12, 9, 12, tzinfo=rome)),
        ]:
            shift.objects.create(
                company=company, staff=person, location=location,
                start_at=start, end_at=end)

        new = self.migrate(self.after)
        days = sorted(new.get_model(
            "scheduling", "DayConfirmation").objects.values_list(
                "date", flat=True))
        self.assertEqual(days, [date(2026, 12, 7), date(2026, 12, 9)])
