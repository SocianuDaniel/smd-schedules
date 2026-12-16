#!/bin/sh
# Ripristina un backup nel database (SOSTITUISCE i dati attuali).
#   sh scripts/restore.sh backups/db-20261216-031500.sql.gz
set -eu

if [ $# -ne 1 ] || [ ! -f "$1" ]; then
    echo "Uso: sh scripts/restore.sh backups/db-AAAAMMGG-HHMMSS.sql.gz" >&2
    exit 1
fi

COMPOSE="docker compose -f docker-compose-deploy.yml"
printf "Questo SOSTITUISCE tutti i dati attuali con %s. Scrivi 'si' per continuare: " "$1"
read -r answer
[ "$answer" = "si" ] || { echo "Annullato."; exit 1; }

$COMPOSE stop app celery
$COMPOSE exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gzip -dc "$1" | $COMPOSE exec -T db sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"' > /dev/null
$COMPOSE start app celery
echo "Ripristino completato."
