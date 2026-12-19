# IP reale del visitatore: davanti a nginx c'e' Caddy (rete Docker).
set_real_ip_from 172.16.0.0/12;
set_real_ip_from 10.0.0.0/8;
set_real_ip_from 192.168.0.0/16;
real_ip_header X-Forwarded-For;
real_ip_recursive on;

# Limiti di richieste per IP: generale e piu' stretto per login/registrazione.
limit_req_zone $binary_remote_addr zone=general:10m rate=15r/s;
limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;
limit_req_status 429;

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

    # Pagine sensibili: poche richieste al minuto per IP.
    location ~ ^/(dash/login|owner/register|dash/password-reset)/?$ {
        limit_req zone=auth burst=5 nodelay;
        uwsgi_pass ${APP_HOST}:${APP_PORT};
        uwsgi_hide_header X-Content-Type-Options;
        uwsgi_hide_header X-Frame-Options;
        uwsgi_hide_header Referrer-Policy;
        include /etc/nginx/uwsgi_params;
    }

    location / {
        limit_req zone=general burst=60 nodelay;
        uwsgi_pass ${APP_HOST}:${APP_PORT};
        uwsgi_hide_header X-Content-Type-Options;
        uwsgi_hide_header X-Frame-Options;
        uwsgi_hide_header Referrer-Policy;
        include /etc/nginx/uwsgi_params;
        client_max_body_size 10M;
        uwsgi_read_timeout 300;
    }
}
