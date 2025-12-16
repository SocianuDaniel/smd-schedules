import os
from django.core.management.base import BaseCommand
from django.contrib.sites.models import Site

class Command(BaseCommand):
    help = "aggiorna il dominio del Site(id=1 da env DJANGO_DOMAIN"

    def handle(self, *args, **options):
        self.stdout.write("Update site  ......")
        domain = os.environ.get("DOMAIN")
        site, created = Site.objects.get_or_create(id=1,domain=domain)
        if not created:
            self.stdout.write(self.style.SUCCESS(f"Sito gia aggiornato  a {domain}"))
        else:
            site.domain = domain
            site.name = domain
            site.save()
            self.stdout.write(self.style.SUCCESS(f"Sito aggiornato a {domain}"))


