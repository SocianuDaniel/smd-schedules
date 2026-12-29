from django.core.management.base import BaseCommand

from dash import gdpr


class Command(BaseCommand):
    help = ("Elimina gli account il cui periodo di ripensamento (7 giorni) "
            "e' scaduto. Da lanciare ogni giorno da cron.")

    def handle(self, *args, **options):
        done = gdpr.purge_due()
        self.stdout.write(f"Account eliminati: {done}")
