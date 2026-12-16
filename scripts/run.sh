#!/bin/sh

set -e

python manage.py wait_for_db
python manage.py collectstatic --noinput
python manage.py migrate
python manage.py update_site_domain

# Comuni e CAP servono una volta sola: si caricano solo a tabella vuota
# (oppure con IMPORT_GEO=1) e un errore qui non ferma l'avvio.
if [ "${IMPORT_GEO:-auto}" = "1" ] || ! python manage.py shell -c \
    "import sys; from core.models import Comune; sys.exit(0 if Comune.objects.exists() else 1)"; then
    python manage.py import_istat_comuni || echo "ATTENZIONE: import comuni non riuscito"
    python manage.py importa_cap || echo "ATTENZIONE: import CAP non riuscito"
fi

python manage.py create_admin_superuser

exec uwsgi --socket :9000 --workers "${UWSGI_WORKERS:-3}" --master \
    --enable-threads --max-requests 2000 --harakiri 120 \
    --module app.wsgi
