import datetime

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

# Contratti creati dai dati gia' presenti sulla scheda dei dipendenti: non
# si conosce la data di assunzione, quindi valgono "da sempre". Si possono
# correggere dalla pagina Contratti di ogni persona.
LEGACY_START = datetime.date(2000, 1, 1)


def staff_hours_to_contracts(apps, schema_editor):
    StaffMember = apps.get_model("scheduling", "StaffMember")
    Contract = apps.get_model("scheduling", "Contract")
    for person in StaffMember.objects.exclude(weekly_hours__isnull=True):
        Contract.objects.create(
            company_id=person.company_id,
            staff_id=person.pk,
            kind="contract",
            start_date=LEGACY_START,
            end_date=None,
            weekly_hours=person.weekly_hours,
            rest_days=person.rest_days,
            note="Dalla scheda del dipendente",
        )


def contracts_to_staff_hours(apps, schema_editor):
    StaffMember = apps.get_model("scheduling", "StaffMember")
    Contract = apps.get_model("scheduling", "Contract")
    for contract in Contract.objects.filter(kind="contract").order_by(
        "start_date"
    ):
        StaffMember.objects.filter(pk=contract.staff_id).update(
            weekly_hours=contract.weekly_hours, rest_days=contract.rest_days
        )


class Migration(migrations.Migration):

    dependencies = [
        ("scheduling", "0005_restdays"),
    ]

    operations = [
        migrations.RenameModel("ContractChange", "Contract"),
        migrations.AlterModelOptions(
            name="contract",
            options={
                "ordering": ["start_date", "id"],
                "verbose_name": "contratto",
                "verbose_name_plural": "contratti",
            },
        ),
        migrations.AlterField(
            model_name="contract",
            name="company",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="contracts",
                to="scheduling.company",
            ),
        ),
        migrations.AlterField(
            model_name="contract",
            name="staff",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="contracts",
                to="scheduling.staffmember",
            ),
        ),
        # Le variazioni gia' presenti restano variazioni; da ora il tipo
        # predefinito e' "contratto".
        migrations.AddField(
            model_name="contract",
            name="kind",
            field=models.CharField(
                choices=[("contract", "Contratto"),
                         ("variation", "Variazione")],
                default="variation", max_length=9, verbose_name="tipo",
            ),
        ),
        migrations.AlterField(
            model_name="contract",
            name="kind",
            field=models.CharField(
                choices=[("contract", "Contratto"),
                         ("variation", "Variazione")],
                default="contract", max_length=9, verbose_name="tipo",
            ),
        ),
        migrations.AddField(
            model_name="contract",
            name="rest_days",
            field=models.CharField(
                blank=True,
                help_text=(
                    "Le ore lavorate in un giorno di riposo sono "
                    "straordinari. In una variazione, se non indichi giorni "
                    "valgono quelli del contratto."
                ),
                max_length=13,
                verbose_name="giorni di riposo",
            ),
        ),
        migrations.AlterField(
            model_name="contract",
            name="end_date",
            field=models.DateField(blank=True, null=True, verbose_name="al"),
        ),
        migrations.RemoveConstraint(
            model_name="contract",
            name="contractchange_end_not_before_start",
        ),
        migrations.AddConstraint(
            model_name="contract",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("end_date__isnull", True),
                             ("end_date__gte", models.F("start_date")),
                             _connector="OR")
                ),
                name="contract_end_not_before_start",
            ),
        ),
        migrations.RunPython(staff_hours_to_contracts, contracts_to_staff_hours),
        migrations.RemoveField(model_name="staffmember", name="weekly_hours"),
        migrations.RemoveField(model_name="staffmember", name="rest_days"),
    ]
