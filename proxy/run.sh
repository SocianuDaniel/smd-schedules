#!/bin/sh
set -e

echo "=== PROXY HTTP START ==="
echo "DOMAIN: ${DOMAIN}"
echo "APP: ${APP_HOST}:${APP_PORT}"

# Genera la config di Nginx: si sostituiscono solo le variabili nostre,
# cosi' i $ di nginx ($uri, $host...) restano intatti.
export CSP_HEADER="${CSP_HEADER:-Content-Security-Policy}"
envsubst '${DOMAIN} ${APP_HOST} ${APP_PORT} ${CSP_HEADER}' \
    < /etc/nginx/default.conf.tpl > /etc/nginx/conf.d/default.conf

nginx -t && echo "Nginx config OK"
exec nginx -g 'daemon off;'
