from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class StaffHoursBecomeContractsTests(TransactionTestCase):
    """0006 sposta le ore della scheda in un contratto e tiene le variazioni."""

    before = [("scheduling", "0005_restdays")]
    after = [("scheduling", "0006_contracts")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()
        )

    def test_data_is_kept(self):
        old = self.migrate(self.before)
        Owner = old.get_model("core", "Owner")
        user_model = old.get_model(
            *__import__("django.conf", fromlist=["settings"]).settings
            .AUTH_USER_MODEL.split("."))
        user = user_model.objects.create(email="m@example.com")
        owner = Owner.objects.create(user=user)
        Company = old.get_model("scheduling", "Company")
        Staff = old.get_model("scheduling", "StaffMember")
        Change = old.get_model("scheduling", "ContractChange")
        company = Company.objects.create(owner=owner, name="Azienda")
        with_hours = Staff.objects.create(
            company=company, first_name="Anna", weekly_hours=20,
            rest_days="6")
        without = Staff.objects.create(company=company, first_name="Luca")
        Change.objects.create(
            company=company, staff=with_hours, start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31), weekly_hours=30, note="ridotto")

        new = self.migrate(self.after)
        Contract = new.get_model("scheduling", "Contract")
        base = Contract.objects.get(staff_id=with_hours.pk, kind="contract")
        self.assertEqual((base.weekly_hours, base.rest_days), (20, "6"))
        self.assertEqual(base.start_date, date(2000, 1, 1))
        self.assertIsNone(base.end_date)
        variation = Contract.objects.get(staff_id=with_hours.pk,
                                         kind="variation")
        self.assertEqual(variation.note, "ridotto")
        self.assertEqual(variation.end_date, date(2026, 12, 31))
        self.assertFalse(Contract.objects.filter(staff_id=without.pk).exists())
        self.assertEqual(Contract.objects.count(), 2)
