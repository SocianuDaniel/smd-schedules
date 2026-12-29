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
- `EMAIL_*`: SMTP per gli inviti ai dipendenti (Gmail richiede una "password per le app"; meglio un SMTP aziendale). Con la casella Aruba: `EMAIL_HOST=smtps.aruba.it`, `EMAIL_PORT=465`, `EMAIL_USE_SSL=1`, `EMAIL_USE_TLS=0`, `EMAIL_HOST_USER=info@bacheko.it`, `DEFAULT_FROM_EMAIL=info@bacheko.it`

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

Quando tutto funziona metti `HSTS_SECONDS=31536000` nel `.env` (header HSTS: i browser useranno solo https). Il sito invia anche `Content-Security-Policy` (con nonce: gli script nelle pagine girano solo se autorizzati) e `Permissions-Policy`; se una pagina o un'icona esterna non carica, metti `CSP_REPORT_ONLY=1` nel `.env` (la policy segnala soltanto) e guarda gli errori nella console del browser.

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

Eliminazione degli account: chi chiede di eliminare l'account ha 7 giorni di
ripensamento; poi serve un comando giornaliero che esegue l'eliminazione.
Aggiungilo nello stesso crontab:

```bash
30 3 * * * cd /home/UTENTE/smd-schedules && docker compose -f docker-compose-deploy.yml --profile https exec -T app python manage.py purge_deleted_accounts >> backups/purge.log 2>&1
```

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

## Appendice: provare tutto su un PC Windows (Docker Desktop)

Va bene per un test, a patto che Docker Desktop sia avviato (backend WSL2) e il PC non vada in sospensione.

1. Dopo `git pull` controlla che `scripts/run.sh` abbia fine riga LF (c'e' un `.gitattributes` che lo impone; se avevi gia' clonato, fai `git rm --cached -r . ; git reset --hard`, oppure riclona).
2. In PowerShell: `Copy-Item .env.sample .env`, poi modifica `.env`. `DJANGO_ALLOWED_HOSTS` e `DOMAIN` devono contenere l'IP del PC in rete (`ipconfig`), oltre a `localhost`.
3. `docker compose -f docker-compose-deploy.yml up -d --build`
4. Se la porta 80 e' occupata (IIS, Skype, ecc.) metti `HTTP_PORT=8080` nel `.env` e apri `http://IP-DEL-PC:8080`.
5. Firewall di Windows: consenti la porta scelta in ingresso solo per la rete privata.
6. Backup: `sh scripts/backup.sh` da Git Bash o WSL.

**Chi puo' collegarsi:**
- Colleghi nella stessa rete/Wi-Fi: basta `http://IP-DEL-PC`, non serve toccare il router.
- Da fuori (casa dei dipendenti): serve il port forwarding 80/443 sul router, IP fisso o DNS dinamico e un dominio. Ti sconsiglio di esporre un PC personale su Internet: preferisci Cloudflare Tunnel o Tailscale, che non richiedono porte aperte e danno HTTPS.

### Dominio DDNS (es. No-IP) con Caddy nel compose

Se hai un dominio DDNS che punta al tuo IP pubblico, il certificato HTTPS lo prende Caddy da solo (profilo `https`):

1. Nel `.env`: `DOMAIN=socianudaniel.ddns.net`, `DJANGO_ALLOWED_HOSTS=socianudaniel.ddns.net`, `HTTPS=1`, `CSRF_TRUSTED_ORIGINS=https://socianudaniel.ddns.net`, `HTTP_BIND=127.0.0.1`, `HTTP_PORT=8080`.
2. Router: inoltra le porte TCP 80 e 443 verso l'IP del PC (assegnagli un IP fisso nel router).
3. Windows: consenti 80 e 443 in ingresso nel firewall.
4. `docker compose -f docker-compose-deploy.yml --profile https up -d --build`
5. Apri `https://socianudaniel.ddns.net`. Il client DDNS (No-IP DUC) deve restare attivo sul PC o sul router.

Se non funziona: il router potrebbe essere dietro CGNAT (l'IP WAN del router e' diverso da quello su https://ifconfig.me) o il provider bloccare la 80; in quel caso usa un tunnel. Il certificato richiede la 80 raggiungibile da fuori.

I link nelle email di notifica usano `https://DOMAIN` (o `http://` se `HTTPS=0`); per cambiarli imposta `SITE_URL` nel `.env`.

## Limiti di richieste e blocco login

- **nginx** (`proxy/default.conf.tpl`): max 15 richieste/s per IP in generale e 10/minuto
  su login, registrazione e reset password (risposta 429). L'IP reale arriva da Caddy
  tramite `X-Forwarded-For`.
- **Django** (`dash/throttle.py`): dopo 8 login sbagliati dallo stesso IP il login
  resta bloccato per 15 minuti. I contatori stanno in Redis (`REDIS_CACHE_URL`,
  gia' impostata in `docker-compose-deploy.yml`).
- Dopo l'aggiornamento: `docker compose -f docker-compose-deploy.yml --profile https up -d --build`
  e poi `restart proxy`.

## Indirizzo del pannello admin

Il pannello Django non sta piu' per forza su `/admin/`: l'indirizzo e' la variabile
`ADMIN_URL` del `.env` (es. `ADMIN_URL=gestione-x7k2q/` → `https://dominio/gestione-x7k2q/`).
Scegli una stringa lunga e casuale; se la variabile manca resta `admin/`.

## Dominio proprio (es. bacheko.it)

1. **DNS** (dal pannello dove hai comprato il dominio), per ogni nome che vuoi usare:
   un record `A` verso l'IP pubblico del server (`bacheko.it`, `www.bacheko.it`,
   `bacheko.com`, `www.bacheko.com`). Se l'IP di casa cambia, resta il DDNS:
   puoi mettere un `CNAME` dal nome verso `socianudaniel.ddns.net` (non per il
   dominio "nudo", dove serve il record `A`).
2. **Router:** porte 80 e 443 verso il server (servono a Let's Encrypt).
3. **`.env`**, con il dominio principale `.it` e gli altri che reindirizzano:
   ```
   DOMAIN=bacheko.it
   EXTRA_DOMAINS=www.bacheko.it bacheko.com www.bacheko.com socianudaniel.ddns.net
   DJANGO_ALLOWED_HOSTS=bacheko.it
   CSRF_TRUSTED_ORIGINS=https://bacheko.it
   HTTPS=1
   DEFAULT_FROM_EMAIL=indirizzo-di-cui-hai-la-casella@...
   ```
   `ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS` contengono solo il principale: gli altri
   nomi vengono reindirizzati da Caddy prima di arrivare a Django.
4. **reCAPTCHA:** nella console Google, nella chiave del sito aggiungi i domini
   `bacheko.it` (e gli altri se vuoi il captcha anche li').
5. Applica: `docker compose -f docker-compose-deploy.yml --profile https up -d --build`.
   Caddy ottiene da solo i certificati; controlla con
   `docker compose -f docker-compose-deploy.yml logs caddy`.

Gli inviti e i link gia' mandati con il vecchio dominio funzionano finche' il vecchio
nome resta in `EXTRA_DOMAINS` (vengono reindirizzati).


## Spostare il sito su un VPS nel cloud (da casa)

Per passare dal server di casa a un VPS (es. Aruba Cloud, 2 vCPU / 4 GB):

1. **Crea il VPS** con Ubuntu 24.04 LTS, IPv4 pubblico e la tua chiave SSH
   (dal pannello del provider). Annota l'IP.
2. **Prepara il server** (come root, una volta):
   ```bash
   scp scripts/server-setup.sh root@IP:/root/
   ssh root@IP "bash /root/server-setup.sh"
   ```
   Poi, da un altro terminale, verifica `ssh deploy@IP` prima di chiudere la
   sessione root. Da qui in poi si lavora come `deploy`.
3. **Scarica il codice** sul VPS:
   ```bash
   git clone https://github.com/SocianuDaniel/smd-schedules.git
   cd smd-schedules && git checkout feature/scheduling-free
   ```
4. **Copia il `.env`** dal server di casa con `scp` (mai via chat o email) e controlla
   che `DOMAIN`, `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `HTTPS=1`,
   `HTTP_BIND=127.0.0.1`, `HTTP_PORT=8080` siano corretti (vedi "Dominio proprio").
   Con 2 GB di RAM metti anche `UWSGI_WORKERS=2` e `CELERY_CONCURRENCY=1`.
5. **Porta i dati da casa**: sul server di casa
   ```bash
   sh scripts/backup.sh        # crea backups/db-....sql.gz
   scp backups/db-....sql.gz deploy@IP:~/smd-schedules/backups/
   ```
   Sul VPS: avvia lo stack, poi ripristina
   ```bash
   docker compose -f docker-compose-deploy.yml --profile https up -d --build
   sh scripts/restore.sh backups/db-....sql.gz
   ```
6. **Prova prima di spostare il DNS**: dal tuo PC aggiungi al file `hosts`
   `IP  bacheko.it` oppure apri `http://IP:...` se hai `HTTP_BIND=0.0.0.0`
   temporaneamente. Accedi e controlla turni e dipendenti.
7. **Sposta il DNS**: i record `A` di `bacheko.it` e `bacheko.com` all'IP del VPS.
   Caddy prende i certificati quando il DNS arriva al server nuovo
   (`docker compose -f docker-compose-deploy.yml logs caddy`).
8. **Backup automatico** nel crontab di `deploy` (vedi sezione 6) e, nel pannello
   del provider, attiva i backup del server.
9. Quando tutto funziona per qualche giorno, spegni lo stack a casa e chiudi le
   porte del router. Aggiorna l'informativa privacy con il nome del fornitore.
