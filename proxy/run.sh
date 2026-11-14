#!/bin/sh
set -e

echo "=== PROXY HTTP START ==="
echo "DOMAIN: ${DOMAIN}"
echo "APP: ${APP_HOST}:${APP_PORT}"

# Genera config Nginx
envsubst < /etc/nginx/default.conf.tpl > /etc/nginx/conf.d/default.conf

nginx -t && echo "✅ Nginx config OK"
exec nginx -g 'daemon off;'
