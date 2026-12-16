#!/bin/sh
# Backup del database in ./backups (da lanciare dalla cartella del progetto).
#   sh scripts/backup.sh
# Tiene gli ultimi 14 giorni. Esempio di cron (ogni notte alle 03:15):
#   15 3 * * * cd /opt/smd-schedules && sh scripts/backup.sh >> backups/backup.log 2>&1
set -eu

COMPOSE="docker compose -f docker-compose-deploy.yml"
DIR="$(dirname "$0")/../backups"
mkdir -p "$DIR"
FILE="$DIR/db-$(date +%Y%m%d-%H%M%S).sql.gz"

# Il nome utente e database arrivano dal .env, dentro il container
$COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$FILE"

# Un dump vuoto (errore) non conta come backup
if [ ! -s "$FILE" ] || [ "$(gzip -dc "$FILE" | wc -c)" -lt 100 ]; then
    rm -f "$FILE"
    echo "$(date): BACKUP FALLITO" >&2
    exit 1
fi

find "$DIR" -name 'db-*.sql.gz' -mtime +14 -delete
echo "$(date): backup ok -> $FILE"
