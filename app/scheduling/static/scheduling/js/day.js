/* Pagina "Pianifica giorno": collega la timeline al server. */
(function () {
  const config = document.getElementById('day-config');
  const initial = JSON.parse(document.getElementById('day-data').textContent);
  const saveButton = document.getElementById('day-save');
  const discardButton = document.getElementById('day-discard');
  const clearButton = document.getElementById('day-clear');
  const statusBox = document.getElementById('day-status');
  const messageBox = document.getElementById('day-messages');
  const sortButton = document.getElementById('day-sort');

  // La barra strumenti resta sotto il menu in alto, qualunque sia la sua altezza.
  const nav = document.querySelector('.app-nav');
  if (nav) {
    document.documentElement.style.setProperty('--nav-h', `${nav.offsetHeight}px`);
  }

  let saved = initial; // ultima versione salvata, per "Annulla modifiche"
  let dirty = false;
  let templates = initial.templates || [];

  const templateSelect = document.getElementById('template-select');
  const loadButton = document.getElementById('template-load');
  const deleteTemplateButton = document.getElementById('template-delete');
  const saveTemplateButton = document.getElementById('template-save');

  function showMessages(messages, kind) {
    messageBox.textContent = '';
    if (!messages.length) return;
    const box = document.createElement('div');
    box.className = `alert alert-${kind} py-2`;
    box.setAttribute('role', 'alert');
    messages.forEach((text) => {
      const line = document.createElement('div');
      line.textContent = text;
      box.appendChild(line);
    });
    messageBox.appendChild(box);
    if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
  }

  function setDirty(value) {
    dirty = value;
    saveButton.disabled = !value;
    discardButton.disabled = !value;
    statusBox.textContent = value ? '● non salvato' : '';
  }

  const master = new MasterTimeline({
    startHour: initial.startHour,
    hours: initial.hours,
    quarterWidth: 16,
    quarterHeight: 30,
    onChange: () => {
      setDirty(true);
      showMessages([], 'info');
    },
    onMessage: (text, kind) => showMessages([text], kind),
  });
  master.confirmRemove = (name, count) => window.confirm(
    `Togliere la riga di ${name}? ${count === 1 ? 'Il suo turno' : `I suoi ${count} turni`} ` +
    'sara cancellato solo se poi salvi ("Annulla modifiche" lo ripristina).'
  );
  master.mount(document.getElementById('timeline-root'));

  // Mansioni della sede: legenda dei colori (si sceglie per blocco con ▾).
  const taskLegend = document.getElementById('task-legend');
  master.onTasks = (tasks) => {
    taskLegend.textContent = '';
    tasks.forEach((task) => {
      const chip = document.createElement('span');
      chip.textContent = task.name;
      chip.style.cssText = `background:${task.color};color:#fff;border-radius:999px;padding:1px 9px;font-weight:600`;
      taskLegend.appendChild(chip);
    });
  };
  master.loadData(initial);
  setDirty(false);

  /* Salva il giorno. Restituisce true se e' andato a buon fine. */
  async function saveDay() {
    const open = master.openRows.length;
    if (open && !window.confirm(
      `Ci sono ${open} posti liberi senza dipendente: non verranno salvati. Salvare lo stesso?`
    )) {
      return false;
    }
    saveButton.disabled = true;
    statusBox.textContent = 'Salvataggio…';
    try {
      const response = await fetch(config.dataset.saveUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': config.dataset.csrf,
        },
        body: JSON.stringify(master.serialize(initial.date, initial.location)),
      });
      const body = await response.json().catch(() => ({}));
      if (response.ok) {
        saved = body;
        master.loadData(body, { keepOpen: true });
        setDirty(master.openRows.length > 0);
        showMessages(
          master.openRows.length
            ? [`Pianificazione salvata. Restano ${master.openRows.length} posti liberi da assegnare.`]
            : ['Pianificazione salvata.'],
          'success'
        );
        return true;
      }
      setDirty(true);
      showMessages(
        body.errors && body.errors.length
          ? body.errors
          : [`Salvataggio non riuscito (errore ${response.status}).`],
        'danger'
      );
    } catch (error) {
      setDirty(true);
      showMessages(['Connessione assente: riprova tra poco.'], 'danger');
    }
    return false;
  }

  saveButton.addEventListener('click', saveDay);

  /* Conferma orari: prima si salvano le modifiche, poi si conferma. */
  const confirmForm = document.getElementById('day-confirm-form');
  if (confirmForm) {
    confirmForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (dirty) {
        if (!(await saveDay())) return;
      }
      if (!window.confirm(
        'Confermare gli orari di questo giorno? I dipendenti li vedranno e riceveranno un avviso.'
      )) return;
      dirty = false;
      confirmForm.submit();
    });
  }
  const reopenForm = document.getElementById('day-reopen-form');
  if (reopenForm) {
    reopenForm.addEventListener('submit', (event) => {
      if (!window.confirm(
        'Riaprire la pianificazione? I dipendenti non vedranno questo giorno finché non lo confermi di nuovo.'
      )) event.preventDefault();
    });
  }

  /* Giorno confermato: la timeline e gli strumenti di modifica sono bloccati. */
  if (config.dataset.confirmed) {
    document.getElementById('timeline-root').classList.add('is-confirmed');
    ['day-sort', 'day-clear', 'template-load', 'template-delete', 'template-save',
      'template-select', 'day-add-row'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.disabled = true;
    });
  }

  const hoursForm = document.getElementById('day-hours-form');
  if (hoursForm) {
    hoursForm.addEventListener('submit', (event) => {
      if (dirty && !window.confirm(
        'Ci sono modifiche non salvate: cambiando l\'orario la pagina si ricarica e le perdi. Continuare?'
      )) {
        event.preventDefault();
      }
    });
  }

  document.getElementById('day-print').addEventListener('click', (event) => {
    if (dirty && !window.confirm(
      'Ci sono modifiche non salvate: la stampa mostra l\'ultima versione salvata. Stampare lo stesso?'
    )) {
      event.preventDefault();
    }
  });

  // Il server manda gia' le righe per orario di inizio; il pulsante serve
  // dopo aver spostato o aggiunto turni.
  sortButton.addEventListener('click', () => {
    master.sortRows();
    showMessages(['Righe riordinate per orario di inizio.'], 'info');
  });

  document.getElementById('day-add-row').addEventListener('click', () => {
    const row = master.addBlankRow();
    if (row) row.nameBox.focus();
  });

  clearButton.addEventListener('click', () => {
    const count = master.employeeRows.reduce(
      (sum, row) => sum + row.turni.filter((turno) => !turno.dataset.locked).length, 0
    ) + master.openRows.length;
    if (!count) {
      showMessages(['Non ci sono turni da togliere.'], 'info');
      return;
    }
    if (!window.confirm(
      `Togliere tutti i ${count} turni di questo giorno? Restano cancellati solo se poi salvi, ` +
      '"Annulla modifiche" li ripristina.'
    )) {
      return;
    }
    const { kept } = master.clearAll();
    showMessages(
      [(count === 1 ? 'Tolto 1 turno.' : `Tolti ${count} turni.`) + (kept ? ` ${kept} turni bloccati sono rimasti.` : '') +
        ' Premi "Salva" per confermare.'],
      kept ? 'warning' : 'info'
    );
  });

  discardButton.addEventListener('click', () => {
    master.loadData(saved);
    setDirty(false);
    showMessages([], 'info');
  });

  /* ---- Template ---- */
  function renderTemplates(selectedId) {
    templateSelect.textContent = '';
    if (!templates.length) {
      const none = document.createElement('option');
      none.textContent = 'Nessun template';
      none.value = '';
      templateSelect.appendChild(none);
    }
    templates.forEach((tpl) => {
      const option = document.createElement('option');
      option.value = tpl.id;
      option.textContent = `${tpl.name} (${tpl.slots.length} turni)`;
      templateSelect.appendChild(option);
    });
    if (selectedId) templateSelect.value = selectedId;
    loadButton.disabled = !templates.length;
    deleteTemplateButton.disabled = !templates.length;
  }
  renderTemplates();

  async function postJson(url, body) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': config.dataset.csrf },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    return { ok: response.ok, status: response.status, data };
  }

  const errorsOf = (data, status) => (
    data.errors && data.errors.length
      ? data.errors
      : [`Operazione non riuscita (errore ${status || 'di rete'}).`]
  );

  // Il menu dei template si chiude con un clic fuori o dopo aver caricato.
  const templateMenu = document.getElementById('template-bar');
  document.addEventListener('click', (event) => {
    if (templateMenu && templateMenu.open && !templateMenu.contains(event.target)) {
      templateMenu.open = false;
    }
  });

  loadButton.addEventListener('click', () => {
    if (templateMenu) templateMenu.open = false;
    const tpl = templates.find((item) => String(item.id) === templateSelect.value);
    if (!tpl) return;
    const { removed, kept, clipped } = master.loadTemplate(tpl);
    const text = [`Template «${tpl.name}» caricato: scegli il dipendente per ogni posto libero.`];
    if (removed) {
      text.push(
        (removed === 1 ? "Ho tolto il turno che c'era" : `Ho tolto i ${removed} turni che c'erano`) +
        ': restano cancellati solo se salvi, "Annulla modifiche" li ripristina.'
      );
    }
    if (kept) text.push(`${kept} turni bloccati (oltre le 24 ore) non si possono togliere e restano.`);
    if (clipped) text.push(`${clipped} turni escono dalla giornata e sono stati accorciati.`);
    showMessages(text, clipped || kept ? 'warning' : 'info');
  });

  saveTemplateButton.addEventListener('click', async () => {
    // Il template si crea dai turni salvati: se ci sono modifiche, salva prima il giorno.
    if (dirty && !(await saveDay())) return;
    const name = window.prompt('Nome del template:');
    if (name === null) return;
    const body = { name, date: initial.date, location: initial.location };
    try {
      let result = await postJson(config.dataset.templateSaveUrl, body);
      if (result.status === 409 && window.confirm(`${errorsOf(result.data, result.status)[0]} Sostituirlo?`)) {
        result = await postJson(config.dataset.templateSaveUrl, { ...body, replace: true });
      }
      if (result.ok) {
        templates = result.data.templates;
        const created = templates.find((item) => item.name.toLowerCase() === name.trim().toLowerCase());
        renderTemplates(created && created.id);
        showMessages(['Template salvato.'], 'success');
      } else if (result.status !== 409) {
        showMessages(errorsOf(result.data, result.status), 'danger');
      }
    } catch (error) {
      showMessages(['Connessione assente: riprova tra poco.'], 'danger');
    }
  });

  deleteTemplateButton.addEventListener('click', async () => {
    const tpl = templates.find((item) => String(item.id) === templateSelect.value);
    if (!tpl || !window.confirm(`Eliminare il template «${tpl.name}»?`)) return;
    try {
      const result = await postJson(config.dataset.templateDeleteUrl, { id: tpl.id });
      if (result.ok) {
        templates = result.data.templates;
        renderTemplates();
        showMessages(['Template eliminato.'], 'success');
      } else {
        showMessages(errorsOf(result.data, result.status), 'danger');
      }
    } catch (error) {
      showMessages(['Connessione assente: riprova tra poco.'], 'danger');
    }
  });

  // Cambio giorno dal calendario: stessa sede.
  const picker = document.getElementById('day-picker');
  if (picker) {
    picker.addEventListener('change', () => {
      if (!picker.value) return;
      if (dirty && !window.confirm('Hai modifiche non salvate. Cambiare giorno?')) {
        picker.value = initial.date;
        return;
      }
      const url = new URL(config.dataset.dayUrl, window.location.origin);
      url.searchParams.set('date', picker.value);
      if (config.dataset.showLocations) url.searchParams.set('location', initial.location);
      dirty = false;
      window.location.href = url.toString();
    });
  }

  document.querySelectorAll('[data-leave]').forEach((link) => {
    link.addEventListener('click', (event) => {
      if (dirty && !window.confirm('Hai modifiche non salvate. Uscire?')) {
        event.preventDefault();
      } else {
        dirty = false;
      }
    });
  });

  window.addEventListener('beforeunload', (event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = '';
    }
  });
})();
