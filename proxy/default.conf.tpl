

  server {
  listen ${LISTEN_PORT} ;
  server_name ${DOMAIN} _;


  location /static {
    alias /vol/static;
    expires 1y;
    add_header Cache-Control "public, immutable";
  }

  location / {
    uwsgi_pass ${APP_HOST}:${APP_PORT};
    include /etc/nginx/uwsgi_params;
    client_max_body_size 10M;
    uwsgi_read_timeout 300;
  }
}

