# Bacheko

Gestione dei turni di lavoro per piccole aziende (bar, ristoranti, negozi):
pianificazione settimanale e giornaliera, sedi, contratti, ferie e permessi,
scambi di turno, area dipendenti. App Django in italiano, sito: https://bacheko.it

## Sviluppo

```bash
cp .env.sample .env        # poi compila i valori
docker compose up --build
docker compose run --rm app sh -c "python manage.py test -t ."
docker compose run --rm app sh -c "flake8"
```

## Struttura

- `app/` codice Django: `scheduling` (turni, contratti, piani), `core`,
  `home`, `owner`, `dash`, `location`, `support`
- `proxy/` nginx e Caddy (HTTPS), `scripts/` backup e setup server

## Altro

- Messa in produzione su un server Ubuntu: vedi [DEPLOY.md](DEPLOY.md)
- Cose da fare e decisioni di prodotto: vedi [ROADMAP.md](ROADMAP.md)
