/* Pagina "Pianifica giorno": collega la timeline al server. */
(function () {
  const config = document.getElementById('day-config');
  const initial = JSON.parse(document.getElementById('day-data').textContent);
  const saveButton = document.getElementById('day-save');
  const discardButton = document.getElementById('day-discard');
  const statusBox = document.getElementById('day-status');
  const messageBox = document.getElementById('day-messages');

  let saved = initial; // ultima versione salvata, per "Annulla modifiche"
  let dirty = false;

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
  }

  function setDirty(value) {
    dirty = value;
    saveButton.disabled = !value;
    discardButton.disabled = !value;
    statusBox.textContent = value ? 'Modifiche non salvate' : '';
  }

  const master = new MasterTimeline({
    startHour: initial.startHour,
    hours: 24,
    quarterWidth: 16,
    quarterHeight: 30,
    onChange: () => {
      setDirty(true);
      showMessages([], 'info');
    },
    onMessage: (text, kind) => showMessages([text], kind),
  });
  master.mount(document.getElementById('timeline-root'));
  master.loadData(initial);
  setDirty(false);

  saveButton.addEventListener('click', async () => {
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
        master.loadData(body);
        setDirty(false);
        showMessages(['Pianificazione salvata.'], 'success');
      } else {
        setDirty(true);
        showMessages(
          body.errors && body.errors.length ? body.errors : ['Salvataggio non riuscito.'],
          'danger'
        );
      }
    } catch (error) {
      setDirty(true);
      showMessages(['Connessione assente: riprova tra poco.'], 'danger');
    }
  });

  discardButton.addEventListener('click', () => {
    master.loadData(saved);
    setDirty(false);
    showMessages([], 'info');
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
