#!/bin/sh
set -e

echo "=== PROXY HTTP START ==="
echo "DOMAIN: ${DOMAIN}"
echo "APP: ${APP_HOST}:${APP_PORT}"

# Genera la config di Nginx: si sostituiscono solo le variabili nostre,
# cosi' i $ di nginx ($uri, $host...) restano intatti.
envsubst '${DOMAIN} ${APP_HOST} ${APP_PORT}' \
    < /etc/nginx/default.conf.tpl > /etc/nginx/conf.d/default.conf

nginx -t && echo "Nginx config OK"
exec nginx -g 'daemon off;'
