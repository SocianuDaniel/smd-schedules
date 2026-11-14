from django.core.management.base import BaseCommand
from core.models import Comune, ComuneCap
import openpyxl
SAVED_FILE_NAME = "gi_cap.xlsx"
class Command(BaseCommand):
    help = 'importa cap dei comuni per il codice istat'

    def handle(self, *args, **options):
        wb = openpyxl.load_workbook(SAVED_FILE_NAME, data_only=True)
        ws = wb.active

        created = 0
        existing = 0
        skipped = 0

        for row in ws.iter_rows(values_only=True):
            if not row or len(row) < 2:
                skipped += 1
                continue

            codice_istat_raw = str(row[0]).strip() if row[0] is not None else ""
            cap_raw = str(row[1]).strip() if row[1] is not None else ""

            if not codice_istat_raw or not cap_raw:
                skipped += 1
                continue

            if codice_istat_raw.lower() in {"codice_istat", "codiceistat"}:
                skipped += 1
                continue

            if cap_raw.lower() == "cap":
                skipped += 1
                continue

            try:
                codice_istat = int(codice_istat_raw)
            except ValueError:
                skipped += 1
                continue

            cap = cap_raw.zfill(5)

            try:
                comune = Comune.objects.get(codice_istat=codice_istat)
            except Comune.DoesNotExist:
                skipped += 1
                continue

            _, was_created = ComuneCap.objects.get_or_create(
                comune=comune,
                cap=cap,
            )

            if was_created:
                created += 1
            else:
                existing += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Import completato: created={created}, existing={existing}, skipped={skipped}"
            )
        )



