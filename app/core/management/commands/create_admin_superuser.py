import os
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

class Command(BaseCommand):
    help = "aggiorna il dominio del Site(id=1 da env DJANGO_DOMAIN"

    def handle(self, *args, **options):
        self.stdout.write("Create admin superuser......")
        email = os.environ.get("ADMIN_EMAIL")
        passw = os.environ.get("ADMIN_PASS")
        if not get_user_model().objects.filter(email=email).exists():

            admin = get_user_model().objects.create_superuser(email, passw)

            self.stdout.write(self.style.SUCCESS(f"Superuser created with for email  {email}"))
        else:
            self.stdout.write(self.style.SUCCESS(f"allready an user with email   {email}"))
