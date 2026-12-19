server {
    listen 80 default_server;
    server_name ${DOMAIN} _;
    server_tokens off;

    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;
    gzip_min_length 1024;

    # Header di sicurezza: li imposta solo nginx (quelli di Django si
    # nascondono sotto, cosi' non risultano doppi).
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()" always;
    # Fonti ammesse: il sito, Bootstrap (jsDelivr), font e icone (Google
    # Fonts, Font Awesome) e reCAPTCHA. Per capire cosa blocca, mettere
    # CSP_HEADER=Content-Security-Policy-Report-Only nel file .env.
    add_header ${CSP_HEADER} "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://kit.fontawesome.com https://www.google.com/recaptcha/ https://www.gstatic.com/recaptcha/; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com https://ka-f.fontawesome.com; font-src 'self' data: https://fonts.gstatic.com https://ka-f.fontawesome.com https://cdn.jsdelivr.net; img-src 'self' data: https://www.gstatic.com https://www.google.com; connect-src 'self' https://ka-f.fontawesome.com https://www.google.com; frame-src https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'" always;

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
