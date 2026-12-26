# Da fare

Note di lavoro per Bacheko. Le voci in alto sono le più vicine.

## Timbrature (servizio facoltativo)

Decisioni prese (26/12/2026):

- **Modulo facoltativo, spento di default.** Il titolare lo attiva solo se ha
  il servizio. Spento: nessun menu, nessun pulsante, le ore lavorate vengono
  dai turni programmati come oggi.
- **Servizio a parte:** acquistabile anche dal piano gratuito; incluso nei
  piani Pro e Business. Servono `clock_in` nel piano (`scheduling/plans.py`)
  e un'opzione "acquistata" per azienda; attivo se una delle due è vera.
- **Timbra il dipendente dal proprio telefono**, già collegato al suo account.
  Eventi: Entrata, Inizio pausa, Fine pausa, Uscita.
- **Anti-furbizia, senza GPS né biometria:**
  - telefono registrato (passkey, sblocco col telefono); cambiarlo richiede
    l'ok del titolare;
  - prova di presenza: il PC o tablet nel locale con la pagina aperta
    comunica la connessione internet del locale (anche se l'IP cambia) e il
    telefono deve arrivare dalla stessa; in aggiunta o in alternativa un QR a
    rotazione (20 s, monouso) mostrato sullo stesso schermo.
- **Fuori sede: non si timbra da remoto.** Se capita raramente, la timbratura
  la inserisce il titolare (o un preposto) a mano, con registro di chi, quando
  e perché. Le correzioni dei turni vanno sempre a registro.
- **Il titolare controlla** con un elenco "Da controllare" giornaliero:
  timbrata fuori sede o da telefono non registrato, entrata senza turno,
  ritardi, uscite anticipate, uscita mancante, pause più corte del previsto,
  timbrate simultanee dallo stesso dispositivo, correzioni manuali.
- **Estrazione ore** per consulente/paghe: ore timbrate + ore di assenza,
  meno ore di contratto = straordinari. Le assenze funzionano come oggi
  (`services.absence_credits`).
- Il permesso a giorno intero oggi usa i turni programmati; con le timbrature
  si può far usare le ore davvero lavorate.
- Non usare foto, riconoscimento facciale o GPS continuo (biometria/controllo
  a distanza: per il Garante sproporzionato). Aggiornare l'informativa privacy
  solo per chi attiva le timbrature; verificare con il consulente del lavoro
  (Statuto dei lavoratori art. 4).
- Il ruolo "preposto" (inserisce e corregge senza essere titolare) arriva con
  i manager dei piani a pagamento; fino ad allora solo il titolare.
- Opzionali più avanti: lettore badge (USB, si comporta da tastiera: il
  campo codice deve accettarlo), tablet fisso con PIN.

Ordine di lavoro proposto: ossatura (interruttore e opzioni nei piani, senza
funzioni) → timbratura dal telefono con verifica della connessione → elenco
"Da controllare" → estrazione ore.

## Altro

- Logo: scegliere tra le due versioni della B fatta con righe (colore e
  simbolo da solo o con il nome).
- Sezione "chi siamo" della landing: nome, anni di esperienza, un aneddoto.
- Contratti: rivedere la pagina solo se serve (per ora resta com'è).
- Piani a pagamento: sedi, aree, manager; orari di apertura fissi per giorno.
- Stampa settimanale: opzioni ore e straordinari anche per la pianificazione
  giornaliera e per il profilo del dipendente.
- Eliminazione account: periodo di ripensamento di 7 giorni.
- Invio email da `info@bacheko.it` invece che da Gmail.
- Pulizia repo: togliere `.idea/` dal controllo versione e
  `scheduling-templates-clear.patch`.
- Server: attivare i backup di Aruba, copiare ogni tanto un backup sul PC,
  cancellare `db-casa.sql.gz` tra qualche giorno.
