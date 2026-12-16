# Deploy su un piccolo server Ubuntu

Guida per mettere l'app su un server Ubuntu (22.04/24.04, anche 1 vCPU / 2 GB RAM) con Docker Compose.
Usa il file `docker-compose-deploy.yml` (quello `docker-compose.yml` e' solo per lo sviluppo).

## 1. Preparare il server

```bash
# Docker (repository ufficiale)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER      # poi esci e rientra

# Firewall: solo SSH e web
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Postgres e Redis NON sono esposti all'esterno: restano nella rete interna di Docker.

## 2. Scaricare il codice e configurare

```bash
git clone https://github.com/SocianuDaniel/smd-schedules.git
cd smd-schedules
git checkout feature/scheduling-free      # o main, dopo la merge
cp .env.sample .env
nano .env
```

Valori da cambiare in `.env`:

- `DB_PASS`, `ADMIN_PASS`: password lunghe
- `DJANGO_SECRET_KEY`: `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` (una chiave NUOVA, mai quelle gia' pubblicate)
- `DJANGO_ALLOWED_HOSTS` e `DOMAIN`: IP del server e/o dominio
- `RECAPTCHA_PUBLIC_KEY` / `RECAPTCHA_PRIVATE_KEY`: chiavi vere da https://www.google.com/recaptcha (le chiavi di test non funzionano con DEBUG spento)
- `EMAIL_*`: SMTP per gli inviti ai dipendenti (Gmail richiede una "password per le app"; meglio un SMTP aziendale)

## 3. Avvio

```bash
docker compose -f docker-compose-deploy.yml up -d --build
docker compose -f docker-compose-deploy.yml logs -f app
```

Al primo avvio vengono eseguiti migrazioni, collectstatic, import di comuni/CAP (solo se la tabella e' vuota) e creazione
dell'amministratore (`ADMIN_EMAIL` / `ADMIN_PASS`). Poi apri `http://IP-DEL-SERVER/`.

## 4. HTTPS (consigliato prima di far entrare dipendenti reali)

Il modo piu' semplice e' Caddy sul server, che ottiene da solo il certificato Let's Encrypt (serve un dominio che punta al server).

In `.env`:

```
HTTP_BIND=127.0.0.1
HTTP_PORT=8080
HTTPS=1
CSRF_TRUSTED_ORIGINS=https://orari.tuodominio.it
DJANGO_ALLOWED_HOSTS=orari.tuodominio.it
DOMAIN=orari.tuodominio.it
```

```bash
sudo apt install -y caddy
echo 'orari.tuodominio.it { reverse_proxy 127.0.0.1:8080 }' | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
docker compose -f docker-compose-deploy.yml up -d
```

Quando tutto funziona puoi mettere `HSTS_SECONDS=31536000`.

## 5. Aggiornare

```bash
git pull
docker compose -f docker-compose-deploy.yml up -d --build
```

(le migrazioni partono da sole all'avvio dell'app).

## 6. Backup e ripristino

```bash
sh scripts/backup.sh          # crea backups/db-AAAAMMDD-HHMMSS.sql.gz, tiene 14 giorni
sh scripts/restore.sh backups/db-....sql.gz
```

Backup automatico ogni notte alle 03:15:

```bash
crontab -e
15 3 * * * cd /home/UTENTE/smd-schedules && sh scripts/backup.sh >> backups/backup.log 2>&1
```

Copia ogni tanto la cartella `backups/` anche fuori dal server.

## 7. Utile

```bash
docker compose -f docker-compose-deploy.yml ps
docker compose -f docker-compose-deploy.yml logs --tail=100 app celery
docker compose -f docker-compose-deploy.yml exec app python manage.py createsuperuser
```

Flower (monitor Celery) e' spento di default e legato solo a 127.0.0.1:

```bash
docker compose -f docker-compose-deploy.yml --profile monitoring up -d flower
ssh -L 5555:127.0.0.1:5555 utente@server     # poi http://localhost:5555
```

Per rifare l'import di comuni/CAP: `docker compose -f docker-compose-deploy.yml exec app python manage.py import_istat_comuni` (e `importa_cap`).
