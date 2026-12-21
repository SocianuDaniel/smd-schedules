/*
 * Timeline per pianificare un giorno: una riga per persona, trascina i turni
 * per spostarli, usa i bordi per ridimensionarli, doppio clic per crearne uno.
 *
 * Basata sul codice originale. Cambiamenti principali:
 *  - eventi "pointer": funziona anche col dito su tablet e telefono
 *  - ridimensionamento a sinistra corretto (prima il blocco scivolava)
 *  - doppio clic: l'inizio e' al quarto d'ora, non solo all'ora
 *  - pulsante "+ turno" e "x" per eliminare (non serve il tasto destro)
 *  - dati dal server (id, pause) e salvataggio, niente file JSON locale
 *  - il riepilogo settimanale e' nel calendario settimanale
 */

const NAME_COL = 150;
const INFO_COL = 210;
const BTN_COL = 112;
const MAX_TURNI = 3;
const MIN_BLOCKS = 4; // un'ora, in quarti d'ora
const DEFAULT_DURATION = 4; // ore

const TURNO_COLOR = '#6366f1';
const CONFLICT_COLOR = '#ef4444';
const LOCKED_COLOR = '#94a3b8';
const OPEN_COLOR = '#ea580c';
const OPEN_BG = '#fff7ed';
const HOUR_LINE = '#94a3b8';
const QUARTER_LINE = '#cbd5e1';
const GRID_LINE = '#e2e8f0';

const pad2 = (n) => String(n).padStart(2, '0');
const formatTime = (hour, minute) => `${pad2(hour)}:${pad2(minute)}`;

class TimelineHeader {
  constructor({ startHour = 0, hours = 24, quarterWidth = 20, quarterHeight = 30 }) {
    this.startHour = startHour;
    this.hours = hours;
    this.quarterWidth = quarterWidth;
    this.quarterHeight = quarterHeight;
    this.root = this.createHeader();
  }

  createHeader() {
    const header = document.createElement('div');
    header.style.display = 'flex';
    header.style.flexDirection = 'row';
    header.style.flex = '0 0 auto';
    header.style.position = 'relative';
    header.style.height = this.quarterHeight + 'px';
    header.style.userSelect = 'none';
    header.style.width = (this.hours * 4 * this.quarterWidth) + 'px';
    header.style.marginBottom = '10px';
    for (let i = 0; i < this.hours; i++) {
      const hourBox = document.createElement('div');
      hourBox.textContent = (this.startHour + i) % 24;
      hourBox.style.width = (this.quarterWidth * 4) + 'px';
      hourBox.style.height = this.quarterHeight + 'px';
      hourBox.style.display = 'flex';
      hourBox.style.alignItems = 'center';
      hourBox.style.justifyContent = 'center';
      hourBox.style.fontWeight = '600';
      hourBox.style.fontSize = '13px';
      hourBox.style.color = '#475569';
      hourBox.style.borderLeft = '1px solid ' + HOUR_LINE;
      hourBox.style.borderBottom = '1px solid ' + GRID_LINE;
      hourBox.style.boxSizing = 'border-box';
      header.appendChild(hourBox);
    }
    return header;
  }

  mount(target) {
    target.appendChild(this.root);
  }
}

class Timeline {
  constructor({ startHour = 0, hours = 24, quarterWidth = 20, quarterHeight = 30 }) {
    this.startHour = startHour;
    this.hours = hours;
    this.quarterWidth = quarterWidth;
    this.quarterHeight = quarterHeight;
    this.root = this.createGrid();
  }

  createGrid() {
    const grid = document.createElement('div');
    grid.style.position = 'relative';
    grid.style.display = 'flex';
    grid.style.flexDirection = 'row';
    grid.style.flex = '0 0 auto';
    grid.style.width = (this.hours * 4 * this.quarterWidth) + 'px';
    grid.style.height = this.quarterHeight + 'px';
    grid.style.backgroundColor = 'white';
    grid.style.userSelect = 'none';
    for (let i = 0; i < this.hours; i++) {
      grid.appendChild(this.createOra(i * 4));
    }
    return grid;
  }

  createOra(baseIndex) {
    const ora = document.createElement('div');
    ora.style.display = 'flex';
    ora.style.flexDirection = 'row';
    ora.style.position = 'relative';
    ora.style.height = this.quarterHeight + 'px';
    ora.style.userSelect = 'none';
    for (let i = 0; i < 4; i++) {
      ora.appendChild(this.createQuarter(baseIndex + i, i));
    }
    return ora;
  }

  createQuarter(index, pos) {
    const q = document.createElement('div');
    q.dataset.index = index;
    q.style.width = this.quarterWidth + 'px';
    q.style.height = this.quarterHeight + 'px';
    q.style.boxSizing = 'border-box';
    q.style.borderBottom = '1px solid ' + GRID_LINE;
    q.style.paddingLeft = '2px';
    q.style.userSelect = 'none';
    if (pos === 0) q.style.borderLeft = '1px solid ' + HOUR_LINE;
    if (pos === 1) q.style.background = 'linear-gradient(to right, ' + QUARTER_LINE + ' 0px, ' + QUARTER_LINE + ' 1px, transparent 1px) left bottom / 3px 50% no-repeat';
    if (pos === 2) q.style.background = 'linear-gradient(to right, ' + QUARTER_LINE + ' 0px, ' + QUARTER_LINE + ' 1px, transparent 1px) left bottom / 3px 75% no-repeat';
    if (pos === 3) q.style.background = 'linear-gradient(to right, ' + QUARTER_LINE + ' 0px, ' + QUARTER_LINE + ' 1px, transparent 1px) left bottom / 3px 50% no-repeat';
    return q;
  }

  /* start: ora di inizio (dalla mezzanotte del giorno), duration: ore. */
  addTurno({ start, duration, id = null, breakMinutes = 0, locked = false, jobTitle = '' }) {
    const turno = this.createTurnoDiv(locked);
    if (id !== null && id !== undefined) turno.dataset.shiftId = id;
    turno.dataset.breakMinutes = breakMinutes;
    if (jobTitle) turno.dataset.jobTitle = jobTitle;

    const totalQuarters = this.hours * 4;
    const startQuarter = Math.min(
      Math.max(Math.round((start - this.startHour) * 4), 0), totalQuarters - 1
    );
    // Un turno che esce dal giorno viene mostrato fino al bordo.
    const quarters = Math.min(
      Math.max(Math.round(duration * 4), 1), totalQuarters - startQuarter
    );
    turno.style.left = (startQuarter * this.quarterWidth) + 'px';
    turno.style.width = (quarters * this.quarterWidth) + 'px';
    this.root.appendChild(turno);
    return turno;
  }

  createTurnoDiv(locked = false) {
    const turno = document.createElement('div');
    turno.className = 'turno';
    Object.assign(turno.style, {
      position: 'absolute',
      top: '0',
      height: this.quarterHeight + 'px',
      boxSizing: 'border-box',
      borderRadius: '8px',
      boxShadow: '0 1px 2px rgba(15,23,42,.18)',
      backgroundColor: locked ? LOCKED_COLOR : TURNO_COLOR,
      cursor: locked ? 'not-allowed' : 'grab',
      userSelect: 'none',
      touchAction: 'none',
      zIndex: '10',
    });

    const label = document.createElement('span');
    label.className = 'turno-label';
    Object.assign(label.style, {
      position: 'absolute',
      inset: '0 36px 0 12px',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      fontSize: '12px',
      fontWeight: '600',
      color: '#fff',
      whiteSpace: 'nowrap',
      overflow: 'hidden',
      pointerEvents: 'none',
    });
    turno.appendChild(label);

    if (locked) {
      turno.dataset.locked = '1';
      turno.title = 'Questo turno continua oltre il giorno: modificalo dal calendario settimanale.';
      return turno;
    }

    this.addDeleteButton(turno);
    this.addTaskButton(turno);
    this.enableDrag(turno);
    this.enableResize(turno);
    return turno;
  }

  addDeleteButton(turno) {
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'turno-delete';
    del.textContent = '×';
    del.title = 'Elimina il turno';
    Object.assign(del.style, {
      position: 'absolute',
      top: '0',
      right: '10px',
      height: '100%',
      padding: '0 4px',
      border: '0',
      background: 'transparent',
      color: '#fff',
      fontSize: '18px',
      lineHeight: '1',
      cursor: 'pointer',
      zIndex: '2',
    });
    del.addEventListener('pointerdown', (e) => e.stopPropagation());
    del.addEventListener('click', (e) => {
      e.stopPropagation();
      turno._ownerRow.deleteTurno(turno);
    });
    turno.appendChild(del);
  }

  /* Piccolo menu per scegliere la mansione del blocco. */
  addTaskButton(turno) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'turno-task';
    btn.textContent = '\u25be';
    btn.title = 'Scegli la mansione';
    Object.assign(btn.style, {
      position: 'absolute',
      top: '0',
      right: '28px',
      height: '100%',
      padding: '0 3px',
      border: '0',
      background: 'transparent',
      color: '#fff',
      fontSize: '14px',
      lineHeight: '1',
      cursor: 'pointer',
      zIndex: '2',
    });
    btn.addEventListener('pointerdown', (e) => e.stopPropagation());
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const row = turno._ownerRow;
      if (row && row.master) row.master.openTaskMenu(turno, btn);
    });
    turno.appendChild(btn);
  }

  /* Segue il puntatore fino al rilascio. */
  trackPointer(onMove, onEnd) {
    const stop = () => {
      document.removeEventListener('pointermove', onMove);
      document.removeEventListener('pointerup', stop);
      document.removeEventListener('pointercancel', stop);
      onEnd();
    };
    document.addEventListener('pointermove', onMove);
    document.addEventListener('pointerup', stop);
    document.addEventListener('pointercancel', stop);
  }

  enableDrag(turno) {
    turno.addEventListener('pointerdown', (e) => {
      if (e.button > 0 || e.target.closest('.resize-handle, .turno-delete, .turno-task')) return;
      e.preventDefault();
      const row = turno._ownerRow;
      const startLeft = parseFloat(turno.style.left) || 0;
      const grab = e.clientX - turno.getBoundingClientRect().left;
      turno.style.cursor = 'grabbing';

      this.trackPointer((ev) => {
        let x = ev.clientX - this.root.getBoundingClientRect().left - grab;
        const max = this.root.clientWidth - parseFloat(turno.style.width);
        x = Math.min(Math.max(x, 0), max);
        x = Math.round(x / this.quarterWidth) * this.quarterWidth;
        turno.style.left = x + 'px';
        row.markConflict(turno);
      }, () => {
        turno.style.cursor = 'grab';
        if (row.hasConflict(turno)) turno.style.left = startLeft + 'px';
        row.markConflict(turno);
        if ((parseFloat(turno.style.left) || 0) !== startLeft) row.changed();
      });
    });
  }

  enableResize(turno) {
    const qw = this.quarterWidth;
    const createHandle = (side) => {
      const h = document.createElement('div');
      h.classList.add('resize-handle');
      Object.assign(h.style, {
        width: '10px',
        height: '100%',
        position: 'absolute',
        top: '0',
        cursor: 'ew-resize',
        background: 'rgba(255,255,255,0.3)',
        touchAction: 'none',
      });
      h.style[side] = '0';
      turno.appendChild(h);
      return h;
    };

    const begin = (handle, apply) => {
      handle.addEventListener('pointerdown', (e) => {
        if (e.button > 0) return;
        e.stopPropagation();
        e.preventDefault();
        const row = turno._ownerRow;
        const startLeft = parseFloat(turno.style.left) || 0;
        const startWidth = parseFloat(turno.style.width);
        const startX = e.clientX;

        this.trackPointer((ev) => {
          apply(ev.clientX - startX, startLeft, startWidth);
          row.markConflict(turno);
        }, () => {
          if (row.hasConflict(turno)) {
            turno.style.left = startLeft + 'px';
            turno.style.width = startWidth + 'px';
          }
          row.markConflict(turno);
          const changed = (parseFloat(turno.style.left) || 0) !== startLeft
            || parseFloat(turno.style.width) !== startWidth;
          if (changed) row.changed();
        });
      });
    };

    // Bordo destro: cambia solo la fine.
    begin(createHandle('right'), (delta, startLeft, startWidth) => {
      let blocks = Math.round((startWidth + delta) / qw);
      const maxBlocks = Math.floor((this.root.clientWidth - startLeft) / qw);
      blocks = Math.min(Math.max(blocks, MIN_BLOCKS), maxBlocks);
      turno.style.width = (blocks * qw) + 'px';
    });

    // Bordo sinistro: la fine resta ferma, cambia solo l'inizio.
    begin(createHandle('left'), (delta, startLeft, startWidth) => {
      const rightEdge = startLeft + startWidth;
      let newLeft = Math.round((startLeft + delta) / qw) * qw;
      newLeft = Math.min(Math.max(newLeft, 0), rightEdge - MIN_BLOCKS * qw);
      turno.style.left = newLeft + 'px';
      turno.style.width = (rightEdge - newLeft) + 'px';
    });
  }

  getTurnoTimeInfo(turno) {
    const left = parseFloat(turno.style.left) || 0;
    const width = parseFloat(turno.style.width) || 0;
    const startQuarter = Math.round(left / this.quarterWidth);
    const durationQuarters = Math.round(width / this.quarterWidth);
    const endQuarter = startQuarter + durationQuarters;
    const startHourRel = Math.floor(startQuarter / 4);
    const startMinuteRel = (startQuarter % 4) * 15;
    const endHourRel = Math.floor(endQuarter / 4);
    const endMinuteRel = (endQuarter % 4) * 15;
    return {
      startQuarter,
      endQuarter,
      // Ore dalla mezzanotte del giorno scelto (puo' superare 24).
      startAbs: this.startHour + startQuarter / 4,
      endAbs: this.startHour + endQuarter / 4,
      start: { hour: (this.startHour + startHourRel) % 24, minute: startMinuteRel },
      end: { hour: (this.startHour + endHourRel) % 24, minute: endMinuteRel },
      duration: {
        hour: Math.floor(durationQuarters / 4),
        minute: (durationQuarters % 4) * 15,
      },
    };
  }
}

class EmployeeRow {
  constructor({ id, name, jobTitle = '', startHour = 6, hours = 24, quarterWidth = 20, quarterHeight = 30 }) {
    this.id = id;
    this.name = name;
    this.jobTitle = jobTitle;
    this.turni = [];
    this.deletedIds = [];
    this.master = null;

    this.root = document.createElement('div');
    this.root.className = 'employee-row';
    this.root.dataset.employeeId = id;
    this.root.style.display = 'flex';
    this.root.style.flexDirection = 'row';
    this.root.style.alignItems = 'center';
    this.root.style.gap = '0px';
    this.root.style.marginBottom = '10px';

    // Le tre colonne a sinistra restano ferme quando si scorre di lato.
    this.leftBox = document.createElement('div');
    Object.assign(this.leftBox.style, {
      display: 'flex',
      alignItems: 'center',
      flex: '0 0 auto',
      position: 'sticky',
      left: '0',
      zIndex: '30',
      background: 'white',
    });

    // Il nome e' un menu: si puo' cambiare persona scegliendo tra chi e'
    // ancora disponibile per il giorno.
    this.nameBox = document.createElement('select');
    this.nameBox.className = 'row-person form-select form-select-sm';
    this.nameBox.setAttribute('aria-label', 'Dipendente di questa riga');
    this.nameBox.style.width = (NAME_COL - 8) + 'px';
    this.nameBox.style.marginRight = '8px';
    this.nameBox.style.fontWeight = '600';
    this.nameBox.addEventListener('change', () => {
      if (this.master && this.master.swapEmployee(this, this.nameBox.value)) return;
      this.refreshPeople(); // rifiutato: torna alla persona di prima
    });

    this.infoBox = document.createElement('div');
    this.infoBox.textContent = '—';
    this.infoBox.style.width = INFO_COL + 'px';
    this.infoBox.style.fontSize = '12px';
    this.infoBox.style.color = '#64748b';
    this.infoBox.style.userSelect = 'none';

    this.addButton = document.createElement('button');
    this.addButton.type = 'button';
    this.addButton.className = 'add-turno btn btn-sm btn-outline-primary';
    this.addButton.textContent = '+ turno';
    this.addButton.style.cursor = 'pointer';
    this.addButton.style.width = (BTN_COL - 10 - 34) + 'px';
    this.addButton.style.marginRight = '4px';
    this.addButton.style.boxSizing = 'border-box';
    this.addButton.addEventListener('click', () => this.addAtFirstFreeSlot());
    this.addButton.disabled = id === null;

    this.removeButton = document.createElement('button');
    this.removeButton.type = 'button';
    this.removeButton.className = 'remove-row btn btn-sm btn-outline-secondary';
    this.removeButton.textContent = '\u2715';
    this.removeButton.title = 'Togli la riga';
    this.removeButton.setAttribute('aria-label', 'Togli la riga di ' + name);
    this.removeButton.style.cursor = 'pointer';
    this.removeButton.style.width = '30px';
    this.removeButton.style.marginRight = '10px';
    this.removeButton.style.padding = '0';
    this.removeButton.style.boxSizing = 'border-box';
    this.removeButton.addEventListener('click', () => {
      if (this.master) this.master.removeEmployeeRow(this);
    });

    this.timeline = new Timeline({ startHour, hours, quarterWidth, quarterHeight });
    this.timeline.root.classList.add('timeline-grid');

    this.leftBox.appendChild(this.nameBox);
    this.leftBox.appendChild(this.infoBox);
    this.leftBox.appendChild(this.addButton);
    this.leftBox.appendChild(this.removeButton);
    this.root.appendChild(this.leftBox);
    this.root.appendChild(this.timeline.root);

    this.enableDoubleClickAddTurno();
  }

  mount(target) {
    target.appendChild(this.root);
  }

  /* Persona attuale piu' quelle ancora libere nel giorno. */
  refreshPeople() {
    const select = this.nameBox;
    select.textContent = '';
    if (this.id === null) {
      const blank = document.createElement('option');
      blank.value = '';
      blank.textContent = '— scegli dipendente —';
      select.appendChild(blank);
    } else {
      const current = document.createElement('option');
      current.value = this.id;
      current.textContent = this.name;
      select.appendChild(current);
    }
    const free = this.master ? this.master.availablePeople() : [];
    free.forEach((person) => {
      const option = document.createElement('option');
      option.value = person.id;
      option.textContent = person.jobTitle ? `${person.name} — ${person.jobTitle}` : person.name;
      select.appendChild(option);
    });
    select.value = this.id === null ? '' : String(this.id);
  }

  notify(message) {
    if (this.master) this.master.notify(`${this.name || 'Nuova riga'}: ${message}`, 'warning');
    else console.warn(message);
  }

  rangeOf(turno) {
    const info = this.timeline.getTurnoTimeInfo(turno);
    return [info.startQuarter, info.endQuarter];
  }

  hasConflict(targetTurno) {
    const [tStart, tEnd] = this.rangeOf(targetTurno);
    for (const other of this.turni) {
      if (other === targetTurno) continue;
      const [oStart, oEnd] = this.rangeOf(other);
      if (tStart < oEnd && oStart < tEnd) return true;
    }
    return false;
  }

  markConflict(turno) {
    if (turno.dataset.locked) return;
    const color = this.master ? this.master.taskColor(turno.dataset.taskId) : null;
    turno.style.backgroundColor = this.hasConflict(turno) ? CONFLICT_COLOR : (color || TURNO_COLOR);
  }

  setTask(turno, taskId) {
    if (taskId === null || taskId === undefined || taskId === '') delete turno.dataset.taskId;
    else turno.dataset.taskId = taskId;
    this.markConflict(turno);
    this.changed();
  }

  /* fromServer: i turni gia' salvati si mostrano sempre, senza controlli. */
  addTurno({ start, duration, id = null, breakMinutes = 0, locked = false, jobTitle = '', taskId = null, fromServer = false }) {
    if (!fromServer && this.turni.length >= MAX_TURNI) {
      this.notify(`massimo ${MAX_TURNI} turni al giorno.`);
      return null;
    }
    const turno = this.timeline.addTurno({ start, duration, id, breakMinutes, locked, jobTitle });
    turno._ownerRow = this;
    if (taskId !== null && taskId !== undefined) turno.dataset.taskId = taskId;
    if (!fromServer && this.hasConflict(turno)) {
      this.notify('il turno si sovrappone a un altro.');
      turno.remove();
      return null;
    }
    this.turni.push(turno);
    this.markConflict(turno);
    if (!fromServer) this.changed();
    else this.updateInfo();
    return turno;
  }

  /* Quarti d'ora liberi a partire da startQuarter, al massimo `wanted`. */
  freeQuartersFrom(startQuarter, wanted) {
    const total = this.timeline.hours * 4;
    let limit = Math.min(startQuarter + wanted, total);
    for (const other of this.turni) {
      const [oStart, oEnd] = this.rangeOf(other);
      if (startQuarter >= oStart && startQuarter < oEnd) return 0;
      if (oStart >= startQuarter) limit = Math.min(limit, oStart);
    }
    return Math.max(limit - startQuarter, 0);
  }

  addAtQuarter(startQuarter) {
    if (this.turni.length >= MAX_TURNI) {
      this.notify(`massimo ${MAX_TURNI} turni al giorno.`);
      return null;
    }
    const free = this.freeQuartersFrom(startQuarter, DEFAULT_DURATION * 4);
    if (free < MIN_BLOCKS) {
      this.notify('non c’è spazio per un turno di almeno un’ora qui.');
      return null;
    }
    return this.addTurno({
      start: this.timeline.startHour + startQuarter / 4,
      duration: free / 4,
      taskId: this.master ? this.master.defaultTaskId : null,
    });
  }

  addAtFirstFreeSlot() {
    const total = this.timeline.hours * 4;
    for (let q = 0; q <= total - MIN_BLOCKS; q++) {
      if (this.freeQuartersFrom(q, DEFAULT_DURATION * 4) >= DEFAULT_DURATION * 4) {
        return this.addAtQuarter(q);
      }
    }
    // Nessuno spazio da 4 ore: prova con quello che c'e'.
    for (let q = 0; q <= total - MIN_BLOCKS; q++) {
      if (this.freeQuartersFrom(q, DEFAULT_DURATION * 4) >= MIN_BLOCKS) {
        return this.addAtQuarter(q);
      }
    }
    this.notify('non c’è spazio libero.');
    return null;
  }

  enableDoubleClickAddTurno() {
    this.timeline.root.addEventListener('dblclick', (e) => {
      if (e.target.closest('.turno')) return;
      const x = e.clientX - this.timeline.root.getBoundingClientRect().left;
      this.addAtQuarter(Math.floor(x / this.timeline.quarterWidth));
    });
  }

  changed() {
    this.updateInfo();
    if (this.master) this.master.changed();
  }

  deleteTurno(turno) {
    if (turno.dataset.shiftId) this.deletedIds.push(Number(turno.dataset.shiftId));
    this.turni = this.turni.filter((t) => t !== turno);
    turno.remove();
    this.changed();
  }

  updateInfo() {
    const infos = this.turni.map((t) => ({ t, info: this.timeline.getTurnoTimeInfo(t) }));
    infos.sort((a, b) => a.info.startQuarter - b.info.startQuarter);
    this.infoBox.textContent = infos.length
      ? infos.map(({ t, info }) =>
        `${formatTime(info.start.hour, info.start.minute)} → ` +
        `${formatTime(info.end.hour, info.end.minute)} ` +
        `(${info.duration.hour}h ${info.duration.minute}m)` +
        (this.master && this.master.taskName(t.dataset.taskId)
          ? ` ${this.master.taskName(t.dataset.taskId)}` : '')
      ).join(' | ')
      : '—';

    for (const { t, info } of infos) {
      const label = t.querySelector('.turno-label');
      const narrow = parseFloat(t.style.width) < this.timeline.quarterWidth * 6;
      label.style.display = narrow ? 'none' : 'flex';
      const taskName = this.master ? this.master.taskName(t.dataset.taskId) : '';
      label.textContent =
        `${formatTime(info.start.hour, info.start.minute)}–` +
        `${formatTime(info.end.hour, info.end.minute)}` +
        (taskName && parseFloat(t.style.width) >= this.timeline.quarterWidth * 10 ? ` · ${taskName}` : '');
      t.title = taskName ? `Mansione: ${taskName}` : '';
    }
    if (this.master) this.master.calculateTotalHours();
  }
}

/*
 * Posto libero: un turno preso da un template, ancora senza persona.
 * Si puo' spostare e ridimensionare; scegliendo un dipendente il turno passa
 * nella sua riga (se non si sovrappone ad altri) e questa riga sparisce.
 * I posti non assegnati non vengono salvati.
 */
class OpenSlotRow {
  constructor({ slot, master }) {
    this.master = master;
    this.jobTitle = slot.job_title || '';
    this.breakMinutes = slot.break_minutes || 0;
    this.taskId = master.hasTask(slot.task) ? slot.task : null;

    this.root = document.createElement('div');
    this.root.className = 'open-row';
    Object.assign(this.root.style, {
      display: 'flex',
      flexDirection: 'row',
      alignItems: 'center',
      marginBottom: '10px',
    });

    const leftBox = document.createElement('div');
    Object.assign(leftBox.style, {
      display: 'flex',
      alignItems: 'center',
      flex: '0 0 auto',
      position: 'sticky',
      left: '0',
      zIndex: '30',
      background: OPEN_BG,
    });

    this.select = document.createElement('select');
    this.select.className = 'open-select form-select form-select-sm';
    this.select.setAttribute('aria-label', 'Dipendente per questo turno');
    this.select.style.width = (NAME_COL - 8) + 'px';
    this.select.style.marginRight = '8px';
    this.fillOptions();
    this.select.addEventListener('change', () => this.assign());

    this.infoBox = document.createElement('div');
    this.infoBox.style.width = INFO_COL + 'px';
    this.infoBox.style.fontSize = '12px';
    this.infoBox.style.color = '#64748b';
    this.infoBox.style.userSelect = 'none';

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'open-remove btn btn-sm btn-outline-secondary';
    remove.textContent = 'rimuovi';
    remove.style.width = (BTN_COL - 10) + 'px';
    remove.style.marginRight = '10px';
    remove.style.boxSizing = 'border-box';
    remove.addEventListener('click', () => this.remove());

    leftBox.append(this.select, this.infoBox, remove);

    this.timeline = new Timeline({
      startHour: master.startHour,
      hours: master.hours,
      quarterWidth: master.quarterWidth,
      quarterHeight: master.quarterHeight,
    });
    this.timeline.root.classList.add('timeline-grid');
    this.root.append(leftBox, this.timeline.root);

    this.turno = this.timeline.addTurno({
      start: slot.start, duration: slot.duration, breakMinutes: this.breakMinutes,
    });
    this.turno._ownerRow = this;
    if (this.taskId !== null) this.turno.dataset.taskId = this.taskId;
    this.turno.style.backgroundColor = OPEN_COLOR;
    this.turni = [this.turno];
    this.updateInfo();
  }

  /* Prima chi ha la stessa mansione, poi tutti gli altri. */
  fillOptions() {
    const select = this.select;
    select.textContent = '';
    const first = document.createElement('option');
    first.value = '';
    first.textContent = '— scegli dipendente —';
    select.appendChild(first);

    const previous = select.value;
    const people = this.master.people;
    const wanted = this.jobTitle.trim().toLowerCase();
    const same = wanted
      ? people.filter((p) => p.jobTitle.trim().toLowerCase() === wanted)
      : [];
    const others = people.filter((p) => !same.includes(p));
    const label = (p) => (p.jobTitle ? `${p.name} — ${p.jobTitle}` : p.name);
    const group = (title, list) => {
      if (!list.length) return;
      const wrap = same.length && others.length ? document.createElement('optgroup') : select;
      if (wrap !== select) {
        wrap.label = title;
        select.appendChild(wrap);
      }
      list.forEach((p) => {
        const option = document.createElement('option');
        option.value = p.id;
        option.textContent = label(p);
        wrap.appendChild(option);
      });
    };
    group(`Mansione: ${this.jobTitle}`, same);
    group('Tutti gli altri', others);
    select.value = previous && people.some((p) => String(p.id) === previous) ? previous : '';
  }

  // Interfaccia usata dal Timeline per i turni (qui non ci sono conflitti).
  hasConflict() { return false; }
  markConflict() {}
  rangeOf(turno) {
    const info = this.timeline.getTurnoTimeInfo(turno);
    return [info.startQuarter, info.endQuarter];
  }
  changed() { this.updateInfo(); this.master.changed(); }
  deleteTurno() { this.remove(); }
  setTask(turno, taskId) {
    this.taskId = (taskId === null || taskId === undefined || taskId === '') ? null : Number(taskId);
    if (this.taskId === null) delete turno.dataset.taskId;
    else turno.dataset.taskId = this.taskId;
    this.changed();
  }

  updateInfo() {
    const info = this.timeline.getTurnoTimeInfo(this.turno);
    const text =
      `${formatTime(info.start.hour, info.start.minute)} → ` +
      `${formatTime(info.end.hour, info.end.minute)} ` +
      `(${info.duration.hour}h ${info.duration.minute}m)`;
    const taskName = this.master.taskName(this.taskId);
    const extra = [taskName, this.jobTitle].filter(Boolean).join(' · ');
    this.infoBox.textContent = extra ? `${text} · ${extra}` : text;
    const label = this.turno.querySelector('.turno-label');
    label.textContent =
      `${formatTime(info.start.hour, info.start.minute)}–` +
      `${formatTime(info.end.hour, info.end.minute)}` +
      (taskName && parseFloat(this.turno.style.width) >= this.timeline.quarterWidth * 10 ? ` · ${taskName}` : '');
  }

  assign() {
    if (!this.select.value) return;
    let target = this.master.employeeRows.find((r) => String(r.id) === this.select.value);
    let fresh = null;
    if (!target) {
      const person = this.master.people.find((p) => String(p.id) === this.select.value);
      target = fresh = person && this.master.addEmployee({
        id: person.id, nome: person.name, jobTitle: person.jobTitle,
      });
    }
    const info = this.timeline.getTurnoTimeInfo(this.turno);
    const created = target && target.addTurno({
      start: info.startAbs,
      duration: info.endAbs - info.startAbs,
      breakMinutes: this.breakMinutes,
      jobTitle: this.jobTitle,
      taskId: this.taskId,
    });
    if (!created) {
      // Conflitto o troppi turni: la riga resta e il motivo e' gia' stato mostrato.
      if (fresh) this.master.removeEmployeeRow(fresh);
      this.select.value = '';
      return;
    }
    this.master.removeOpenRow(this);
  }

  remove() {
    this.master.removeOpenRow(this);
    this.master.changed();
  }
}

class MasterTimeline {
  constructor({
    startHour = 6, hours = 24, quarterWidth = 20, quarterHeight = 30,
    onChange = () => {}, onMessage = null,
  }) {
    this.startHour = startHour;
    this.hours = hours;
    this.quarterWidth = quarterWidth;
    this.quarterHeight = quarterHeight;
    this.onChange = onChange;
    this.onMessage = onMessage;
    this.employeeRows = [];
    this.removedRows = [];
    this.openRows = [];
    this.people = []; // tutti i disponibili del giorno: { id, name, jobTitle }
    this.tasks = []; // mansioni della sede: { id, name, color }
    this.defaultTaskId = null;

    this.root = document.createElement('div');
    this.root.style.display = 'flex';
    this.root.style.flexDirection = 'column';
    this.root.style.width = 'max-content';

    this.headerRow = this.createHeaderRow();
    this.root.appendChild(this.headerRow);

    // Posti liberi da template: sopra le righe delle persone.
    this.openContainer = document.createElement('div');
    this.openContainer.style.display = 'flex';
    this.openContainer.style.flexDirection = 'column';
    this.root.appendChild(this.openContainer);

    this.rowsContainer = document.createElement('div');
    this.rowsContainer.style.display = 'flex';
    this.rowsContainer.style.flexDirection = 'column';
    this.root.appendChild(this.rowsContainer);

    // "Aggiungi riga": in basso a sinistra, subito dopo l'ultima riga.
    this.footer = document.createElement('div');
    this.footer.className = 'timeline-footer';
    this.footer.style.position = 'sticky';
    this.footer.style.left = '0';
    this.footer.style.alignSelf = 'flex-start';
    this.addRowButton = document.createElement('button');
    this.addRowButton.type = 'button';
    this.addRowButton.id = 'day-add-row';
    this.addRowButton.className = 'btn btn-outline-primary btn-sm';
    this.addRowButton.textContent = '+ Aggiungi riga';
    this.footer.appendChild(this.addRowButton);
    this.root.appendChild(this.footer);

    this.totalBox = document.createElement('div');
    this.totalBox.style.fontSize = '18px';
    this.totalBox.style.fontWeight = 'bold';
    this.totalBox.style.marginTop = '10px';
    this.totalBox.style.position = 'sticky';
    this.totalBox.style.left = '0';
    this.root.appendChild(this.totalBox);
    this.calculateTotalHours();
  }

  mount(target) {
    target.appendChild(this.root);
  }

  hasTask(id) {
    return id !== null && id !== undefined && this.tasks.some((t) => t.id === Number(id));
  }

  findTask(id) {
    if (id === null || id === undefined || id === '') return null;
    return this.tasks.find((t) => t.id === Number(id)) || null;
  }

  taskColor(id) {
    const task = this.findTask(id);
    return task ? task.color : null;
  }

  taskName(id) {
    const task = this.findTask(id);
    return task ? task.name : '';
  }

  /* Menu a comparsa con le mansioni della sede. */
  openTaskMenu(turno, anchor) {
    this.closeTaskMenu();
    const row = turno._ownerRow;
    const menu = document.createElement('div');
    menu.className = 'task-menu';
    Object.assign(menu.style, {
      position: 'fixed',
      zIndex: '1000',
      background: '#fff',
      border: '1px solid #e2e8f0',
      borderRadius: '10px',
      boxShadow: '0 10px 30px rgba(15,23,42,.18)',
      padding: '6px',
      minWidth: '170px',
      fontSize: '13px',
    });
    const add = (id, name, color) => {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'task-menu-item';
      Object.assign(item.style, {
        display: 'flex', alignItems: 'center', gap: '8px', width: '100%',
        border: '0', background: 'transparent', padding: '6px 8px',
        borderRadius: '6px', textAlign: 'left', cursor: 'pointer',
      });
      item.addEventListener('mouseenter', () => { item.style.background = '#f1f5f9'; });
      item.addEventListener('mouseleave', () => { item.style.background = 'transparent'; });
      const dot = document.createElement('span');
      Object.assign(dot.style, {
        width: '12px', height: '12px', borderRadius: '4px', flex: 'none',
        background: color || '#e2e8f0',
      });
      const text = document.createElement('span');
      text.textContent = name;
      item.append(dot, text);
      if (String(turno.dataset.taskId || '') === String(id === null ? '' : id)) item.style.fontWeight = '700';
      item.addEventListener('click', (e) => {
        e.stopPropagation();
        this.closeTaskMenu();
        row.setTask(turno, id);
      });
      menu.appendChild(item);
    };
    add(null, 'Nessuna mansione', null);
    this.tasks.forEach((task) => add(task.id, task.name, task.color));
    if (!this.tasks.length) {
      const hint = document.createElement('div');
      hint.style.cssText = 'padding:6px 8px;color:#64748b;max-width:220px';
      hint.textContent = 'Nessuna mansione per questa sede: creale dalla pagina Mansioni.';
      menu.appendChild(hint);
    }
    document.body.appendChild(menu);
    const rect = anchor.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - menu.offsetWidth - 8)) + 'px';
    const below = rect.bottom + 4;
    menu.style.top = (below + menu.offsetHeight > window.innerHeight
      ? Math.max(8, rect.top - menu.offsetHeight - 4) : below) + 'px';
    this.taskMenu = menu;
    this.taskMenuClose = (e) => {
      if (!menu.contains(e.target)) this.closeTaskMenu();
    };
    setTimeout(() => document.addEventListener('pointerdown', this.taskMenuClose), 0);
  }

  closeTaskMenu() {
    if (this.taskMenu) this.taskMenu.remove();
    if (this.taskMenuClose) document.removeEventListener('pointerdown', this.taskMenuClose);
    this.taskMenu = null;
    this.taskMenuClose = null;
  }

  notify(message, kind = 'warning') {
    if (this.onMessage) this.onMessage(message, kind);
    else console.warn(message);
  }

  changed() {
    this.onChange();
  }

  createHeaderRow() {
    const row = document.createElement('div');
    row.style.display = 'flex';
    row.style.flexDirection = 'row';
    row.style.alignItems = 'center';

    // Spazio sopra le colonne nome, info e pulsante (stessa larghezza delle righe).
    const spacer = document.createElement('div');
    spacer.style.flex = '0 0 auto';
    spacer.style.width = (NAME_COL + INFO_COL + BTN_COL) + 'px';
    spacer.style.height = this.quarterHeight + 'px';
    spacer.style.position = 'sticky';
    spacer.style.left = '0';
    spacer.style.zIndex = '30';
    spacer.style.background = 'white';
    row.appendChild(spacer);

    const header = new TimelineHeader({
      startHour: this.startHour,
      hours: this.hours,
      quarterWidth: this.quarterWidth,
      quarterHeight: this.quarterHeight,
    });
    row.appendChild(header.root);
    return row;
  }

  addEmployee(dipendente) {
    const row = new EmployeeRow({
      id: dipendente.id,
      name: dipendente.nome,
      jobTitle: dipendente.jobTitle || '',
      startHour: this.startHour,
      hours: this.hours,
      quarterWidth: this.quarterWidth,
      quarterHeight: this.quarterHeight,
    });
    row.master = this;
    this.employeeRows.push(row);
    this.rowsContainer.appendChild(row.root);
    // Se la persona era stata tolta in questa sessione, i suoi turni salvati
    // restano da cancellare: li prende in carico la nuova riga.
    row.deletedIds.push(...this.takeRemoved(dipendente.id));
    this.refreshSelects();
    this.calculateTotalHours();
    return row;
  }

  takeRemoved(id) {
    if (id === null || id === undefined) return [];
    const found = this.removedRows.filter((r) => String(r.id) === String(id));
    this.removedRows = this.removedRows.filter((r) => !found.includes(r));
    return found.flatMap((r) => r.deleted);
  }

  /* Persone del giorno che non hanno ancora una riga. */
  availablePeople() {
    const used = new Set(this.employeeRows.map((r) => String(r.id)));
    return this.people.filter((p) => !used.has(String(p.id)));
  }

  refreshSelects() {
    this.employeeRows.forEach((row) => row.refreshPeople());
    this.openRows.forEach((row) => { row.fillOptions(); });
  }

  /* Primo inizio dei turni di una riga (in ore dalla mezzanotte), oppure
     null se non ne ha. */
  firstStart(row) {
    const starts = row.turni.map((t) => row.timeline.getTurnoTimeInfo(t).startAbs);
    return starts.length ? Math.min(...starts) : null;
  }

  /* Riordina le righe per orario di inizio del primo turno; a parita'
     di inizio per fine e poi per nome. Le righe senza turni restano in
     fondo, nel loro ordine. Non e' una modifica da salvare. */
  sortRows() {
    const key = (row) => {
      const start = this.firstStart(row);
      if (start === null) return null;
      const end = Math.min(...row.turni.map((t) => row.timeline.getTurnoTimeInfo(t).endAbs));
      return [start, end];
    };
    const compare = (a, b) => {
      const ka = a.key;
      const kb = b.key;
      if (ka === null && kb === null) return a.index - b.index;
      if (ka === null) return 1;
      if (kb === null) return -1;
      return (ka[0] - kb[0]) || (ka[1] - kb[1])
        || String(a.row.name).localeCompare(String(b.row.name), 'it')
        || (a.index - b.index);
    };
    const order = (rows) => rows
      .map((row, index) => ({ row, index, key: key(row) }))
      .sort(compare)
      .map((item) => item.row);

    this.employeeRows = order(this.employeeRows);
    this.employeeRows.forEach((row) => this.rowsContainer.appendChild(row.root));
    this.openRows = this.openRows.slice().sort((a, b) => {
      const ia = a.timeline.getTurnoTimeInfo(a.turno).startAbs;
      const ib = b.timeline.getTurnoTimeInfo(b.turno).startAbs;
      return ia - ib;
    });
    this.openRows.forEach((row) => this.openContainer.appendChild(row.root));
  }

  /* Riga vuota: si sceglie la persona dal suo menu. */
  addBlankRow() {
    if (!this.availablePeople().length) {
      this.notify('Tutti i dipendenti disponibili hanno gia\' una riga.', 'info');
      return null;
    }
    const row = this.addEmployee({ id: null, nome: '', jobTitle: '' });
    this.changed();
    return row;
  }

  /* Mette un'altra persona al posto di quella della riga: i turni passano
     a lei (come turni nuovi) e quelli gia' salvati della persona di prima
     si cancellano con "Salva". Restituisce false se non si puo'. */
  swapEmployee(row, newId) {
    const person = this.people.find((p) => String(p.id) === String(newId));
    if (!person || String(person.id) === String(row.id)) return false;
    if (this.employeeRows.some((r) => String(r.id) === String(person.id))) return false;
    if (row.turni.some((turno) => turno.dataset.locked)) {
      this.notify(`${row.name}: ha turni bloccati che escono dalla giornata, non si puo' cambiare persona.`);
      return false;
    }
    const moved = row.turni.map((turno) => {
      const info = row.timeline.getTurnoTimeInfo(turno);
      return {
        start: info.startAbs,
        duration: info.endAbs - info.startAbs,
        breakMinutes: Number(turno.dataset.breakMinutes || 0),
        jobTitle: turno.dataset.jobTitle || '',
        taskId: turno.dataset.taskId ? Number(turno.dataset.taskId) : null,
      };
    });
    const saved = [...row.deletedIds];
    for (const turno of row.turni) {
      if (turno.dataset.shiftId) saved.push(Number(turno.dataset.shiftId));
    }
    const next = new EmployeeRow({
      id: person.id,
      name: person.name,
      jobTitle: person.jobTitle || '',
      startHour: this.startHour,
      hours: this.hours,
      quarterWidth: this.quarterWidth,
      quarterHeight: this.quarterHeight,
    });
    next.master = this;
    this.rowsContainer.insertBefore(next.root, row.root);
    this.employeeRows = this.employeeRows.map((r) => (r === row ? next : r));
    row.root.remove();
    if (row.id !== null && saved.length) {
      this.removedRows.push({ id: row.id, deleted: saved });
    }
    next.deletedIds.push(...this.takeRemoved(person.id));
    moved.forEach((turno) => next.addTurno(turno));
    this.refreshSelects();
    this.calculateTotalHours();
    this.changed();
    return true;
  }

  /* Toglie la riga di una persona dal giorno: i suoi turni sono cancellati
     (quelli gia' salvati davvero solo con "Salva"). I turni bloccati non si
     possono cancellare da qui, quindi in quel caso la riga resta. */
  removeEmployeeRow(row) {
    if (row.turni.some((turno) => turno.dataset.locked)) {
      this.notify(`${row.name}: ha turni bloccati che escono dalla giornata, la riga non si puo' togliere.`);
      return false;
    }
    const count = row.turni.length;
    if (count && this.confirmRemove
        && !this.confirmRemove(row.name, count)) {
      return false;
    }
    const saved = [...row.deletedIds];
    for (const turno of row.turni) {
      if (turno.dataset.shiftId) saved.push(Number(turno.dataset.shiftId));
    }
    if (row.id !== null && saved.length) this.removedRows.push({ id: row.id, deleted: saved });
    this.employeeRows = this.employeeRows.filter((r) => r !== row);
    row.root.remove();
    this.refreshSelects();
    this.calculateTotalHours();
    this.changed();
    return true;
  }

  clear() {
    this.employeeRows = [];
    this.removedRows = [];
    this.people = [];
    this.rowsContainer.textContent = '';
    this.calculateTotalHours();
  }

  clearOpenRows() {
    this.openRows = [];
    this.openContainer.textContent = '';
  }

  /* Dati dei posti liberi attuali (per rimetterli dopo un ricaricamento). */
  openSlots() {
    return this.openRows.map((row) => {
      const info = row.timeline.getTurnoTimeInfo(row.turno);
      return {
        start: info.startAbs,
        duration: info.endAbs - info.startAbs,
        break_minutes: row.breakMinutes,
        job_title: row.jobTitle,
        task: row.taskId,
      };
    });
  }

  addOpenSlot(slot) {
    const row = new OpenSlotRow({ slot, master: this });
    this.openRows.push(row);
    this.openContainer.appendChild(row.root);
    return row;
  }

  removeOpenRow(row) {
    this.openRows = this.openRows.filter((r) => r !== row);
    row.root.remove();
  }

  /* Toglie tutti i turni dalle righe e i posti liberi. I turni "bloccati"
     (che escono dalla giornata) non si possono modificare e restano.
     I turni gia' salvati vengono cancellati davvero solo con "Salva". */
  clearAll() {
    let removed = 0;
    let kept = 0;
    for (const row of this.employeeRows) {
      for (const turno of [...row.turni]) {
        if (turno.dataset.locked) {
          kept += 1;
        } else {
          row.deleteTurno(turno);
          removed += 1;
        }
      }
    }
    const open = this.openRows.length;
    this.clearOpenRows();
    if (removed || open) this.changed();
    return { removed, kept, open };
  }

  /* Carica un template come posti liberi, al posto di quello che c'e' nel
     giorno. Restituisce quanti turni sono stati tolti, quanti bloccati sono
     rimasti e quanti del template sono stati accorciati perche' uscivano
     dalla giornata. */
  loadTemplate(template) {
    const { removed, kept } = this.clearAll();
    let clipped = 0;
    const limit = this.startHour + this.hours;
    for (const slot of template.slots) {
      if (slot.start < this.startHour || slot.start + slot.duration > limit) clipped += 1;
      this.addOpenSlot(slot);
    }
    if (template.slots.length) this.changed();
    return { removed, kept, clipped };
  }

  /* data: { employees: [{ id, name, shifts: [{ id, start, duration, break_minutes, locked }] }] } */
  loadData(data, { keepOpen = false } = {}) {
    const open = keepOpen ? this.openSlots() : [];
    this.tasks = (data.tasks || []).map((t) => ({ id: Number(t.id), name: t.name, color: t.color }));
    if (!this.hasTask(this.defaultTaskId)) this.defaultTaskId = null;
    this.closeTaskMenu();
    this.clear();
    this.clearOpenRows();
    this.people = data.employees.map((person) => ({
      id: person.id, name: person.name, jobTitle: person.job_title || '',
    }));
    // Se nel giorno ci sono turni, si caricano solo le persone che li hanno.
    const anyShifts = data.employees.some((person) => person.shifts.length);
    for (const person of data.employees) {
      if (anyShifts && !person.shifts.length) continue;
      const row = this.addEmployee({
        id: person.id, nome: person.name, jobTitle: person.job_title || '',
      });
      for (const shift of person.shifts) {
        row.addTurno({
          start: shift.start,
          duration: shift.duration,
          id: shift.id,
          breakMinutes: shift.break_minutes || 0,
          jobTitle: shift.job_title || '',
          taskId: shift.task === null || shift.task === undefined ? null : Number(shift.task),
          locked: Boolean(shift.locked),
          fromServer: true,
        });
      }
    }
    open.forEach((slot) => this.addOpenSlot(slot));
    this.refreshSelects();
    if (this.onTasks) this.onTasks(this.tasks, this.defaultTaskId);
  }

  /* Formato atteso dal server. */
  serialize(date, location) {
    return {
      date,
      location,
      employees: this.removedRows.map((row) => ({
        id: row.id, deleted: row.deleted, shifts: [],
      })).concat(this.employeeRows.filter((row) => row.id !== null).map((row) => ({
        id: row.id,
        deleted: row.deletedIds,
        shifts: row.turni.map((turno) => {
          const id = turno.dataset.shiftId ? Number(turno.dataset.shiftId) : null;
          if (turno.dataset.locked) return { id, locked: true };
          const info = row.timeline.getTurnoTimeInfo(turno);
          const shift = {
            id, start: info.startAbs, end: info.endAbs,
            task: turno.dataset.taskId ? Number(turno.dataset.taskId) : null,
          };
          if (id === null) {
            // Turno nuovo (ad esempio da un template): porta mansione e pausa.
            shift.job_title = turno.dataset.jobTitle || '';
            shift.break_minutes = Number(turno.dataset.breakMinutes || 0);
          }
          return shift;
        }),
      }))),
    };
  }

  /* Ore lavorate, tolte le pause dei turni gia' salvati. */
  calculateTotalHours() {
    let totalMinutes = 0;
    for (const row of this.employeeRows) {
      for (const turno of row.turni) {
        const info = row.timeline.getTurnoTimeInfo(turno);
        const worked = info.duration.hour * 60 + info.duration.minute
          - Number(turno.dataset.breakMinutes || 0);
        totalMinutes += Math.max(worked, 0);
      }
    }
    const hours = Math.floor(totalMinutes / 60);
    const minutes = totalMinutes % 60;
    this.totalBox.textContent = `Totale ore: ${hours}h ${minutes}m`;
  }
}
