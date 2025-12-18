#!/bin/sh
echo "$(date): Rinnovo certificati..."
certbot renew --quiet
if [ $? -eq 0 ]; then
    nginx -s reload
    echo "$(date): Certificati rinnovati!"
fi
