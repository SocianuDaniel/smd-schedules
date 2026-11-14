import urllib.request
from pathlib import Path
import pandas as pd
from django.core.management.base import BaseCommand
from django.db import transaction
from core.models import Regione, Provincia, Comune

# URL e file costanti
ISTAT_XLSX_URL = "https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-italiani.xlsx"
SAVED_FILE_NAME = "comuni_italiani.xlsx"


def clean(val):
    if pd.isna(val): return None
    if isinstance(val, str):
        val = val.strip()
        return val if val else None
    return val


class Command(BaseCommand):
    help = "Importazione COMPLETA dati ISTAT (tutte le colonne)"

    def handle(self, *args, **options):
        # 1. Download
        file_path = Path(SAVED_FILE_NAME)
        if not file_path.exists():
            self.stdout.write("Scaricamento file ISTAT...")
            urllib.request.urlretrieve(ISTAT_XLSX_URL, file_path)

        # 2. Lettura
        df = pd.read_excel(file_path, sheet_name=0)

        # 3. Import Atomico
        with transaction.atomic():
            for _, row in df.iterrows():
                # Dati base necessari per validare la riga
                denominazione = clean(row.get("Denominazione (Italiana e straniera)"))
                codice_istat = clean(row.get("Codice Comune formato alfanumerico"))

                # SALTA righe di intestazione o incomplete
                if not denominazione or not codice_istat:
                    continue

                # REGIONE
                regione, _ = Regione.objects.update_or_create(
                    codice_istat=int(row["Codice Regione"]),
                    defaults={
                        "codice_ripartizione_geografica": int(row["Codice Ripartizione Geografica"]),
                        "ripartizione_geografica": clean(row["Ripartizione geografica"]),
                        "nome": clean(row["Denominazione Regione"]),
                        "codice_nuts1_2021": clean(row.get("Codice NUTS1 2021")),
                        "codice_nuts2_2021": clean(row.get("Codice NUTS2 2021 (3) ")),
                        "codice_nuts1_2024": clean(row.get("Codice NUTS1 2024")),
                        "codice_nuts2_2024": clean(row.get("Codice NUTS2 2024 (3) ")),
                    }
                )

                # PROVINCIA
                provincia, _ = Provincia.objects.update_or_create(
                    codice_istat=int(row["Codice dell'Unità territoriale sovracomunale \n(valida a fini statistici)"]),
                    defaults={
                        "codice_storico": int(row["Codice Provincia (Storico)(1)"]),
                        "nome": clean(
                            row["Denominazione dell'Unità territoriale sovracomunale \n(valida a fini statistici)"]),
                        "tipologia": int(row["Tipologia di Unità territoriale sovracomunale "]),
                        "sigla_automobilistica": clean(row["Sigla automobilistica"]),
                        "regione": regione,
                        "codice_nuts3_2021": clean(row.get("Codice NUTS3 2021")),
                        "codice_nuts3_2024": clean(row.get("Codice NUTS3 2024")),
                    }
                )

                # COMUNE
                Comune.objects.update_or_create(
                    codice_istat=int(codice_istat),
                    defaults={
                        "progressivo_comune": int(row["Progressivo del Comune (2)"]),
                        "denominazione": denominazione,
                        "denominazione_italiana": clean(row["Denominazione in italiano"]),
                        "denominazione_altra_lingua": clean(row.get("Denominazione altra lingua")),
                        "codice_catastale": clean(row["Codice Catastale del Comune"]),
                        "capoluogo": bool(
                            int(row["Flag Comune capoluogo di Provincia/Città metropolitana/libero consorzio"])),
                        "codice_numerico": int(row["Codice Comune formato numerico"]),
                        "codice_numerico_107_2017_2025": int(
                            row["Codice Comune numerico con 107 Province (dal 2017 al 2025)"]),
                        "codice_numerico_110_2010_2016": int(
                            row["Codice Comune numerico con 110 Province (dal 2010 al 2016)"]),
                        "codice_numerico_107_2006_2009": int(
                            row["Codice Comune numerico con 107 Province (dal 2006 al 2009)"]),
                        "codice_numerico_103_1995_2005": int(
                            row["Codice Comune numerico con 103 Province (dal 1995 al 2005)"]),
                        "regione": regione,
                        "provincia": provincia,

                    }
                )

        self.stdout.write(self.style.SUCCESS("Importazione COMPLETA terminata!"))