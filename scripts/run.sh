#!/bin/sh

set -e

python manage.py wait_for_db
python manage.py collectstatic --noinput
python manage.py migrate
python manage.py update_site_domain
python manage.py create_admin_superuser

uwsgi --socket :9000 --workers 4 --master --enable-threads --module app.wsgi