FROM nginx:alpine
LABEL maintainer="smdonline.net"

RUN apk add --no-cache bash netcat-openbsd

RUN mkdir -p /vol/static

COPY ./default.conf.tpl /etc/nginx/default.conf.tpl
COPY ./uwsgi_params /etc/nginx/uwsgi_params
COPY ./run.sh /run.sh

ENV APP_HOST=app
ENV APP_PORT=9000

RUN sed -i 's/\r$//' /run.sh /etc/nginx/default.conf.tpl /etc/nginx/uwsgi_params && chmod +x /run.sh

VOLUME ["/vol/static"]
EXPOSE 80

CMD ["/run.sh"]
