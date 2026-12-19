server {
    listen 80 default_server;
    server_name ${DOMAIN} _;
    server_tokens off;

    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;
    gzip_min_length 1024;

    # Header di sicurezza: li imposta nginx (quelli di Django si
    # nascondono sotto, cosi' non risultano doppi).
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()" always;
    # La Content-Security-Policy (con nonce per richiesta) la manda Django.

    location /static/ {
        alias /vol/web/static/;
        expires 1y;
        add_header Cache-Control "public, immutable";
        add_header X-Content-Type-Options "nosniff" always;
        access_log off;
    }

    location /media/ {
        alias /vol/web/media/;
        expires 7d;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Content-Security-Policy "default-src 'none'; sandbox" always;
        access_log off;
    }

    location / {
        uwsgi_pass ${APP_HOST}:${APP_PORT};
        uwsgi_hide_header X-Content-Type-Options;
        uwsgi_hide_header X-Frame-Options;
        uwsgi_hide_header Referrer-Policy;
        include /etc/nginx/uwsgi_params;
        client_max_body_size 10M;
        uwsgi_read_timeout 300;
    }
}
