#!/bin/sh
set -e

echo "=== PROXY HTTP START ==="
echo "DOMAIN: ${DOMAIN}"
echo "APP: ${APP_HOST}:${APP_PORT}"

# Attesa app Django
while ! nc -z ${APP_HOST} ${APP_PORT} 2>/dev/null; do
    echo "App non pronta, attesa..."
    sleep 2
done
echo "✅ App Django pronta!"

# Genera config Nginx
envsubst < /etc/nginx/default.conf.tpl > /etc/nginx/conf.d/default.conf

nginx -t && echo "✅ Nginx config OK"
exec nginx -g 'daemon off;'
