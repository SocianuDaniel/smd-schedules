import os
from django.core.management.base import BaseCommand
from django.contrib.sites.models import Site


class Command(BaseCommand):
    help = "aggiorna il dominio del Site(id=1 da env DJANGO_DOMAIN"

    def handle(self, *args, **options):
        self.stdout.write("Update site  ......")
        domain = os.environ.get("DOMAIN") or "mysite.com"
        site, created = Site.objects.get_or_create(id=1)

        site.domain = domain
        site.name = domain + "---socianu"
        site.save()
        self.stdout.write(self.style.SUCCESS(f"Sito aggiornato a {domain}"))


