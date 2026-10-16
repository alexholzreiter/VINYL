// "Deine Plattensammlung": every recognised record in a coverflow, with play counts
// and the favourite song. Data comes from /api/collection and lives on the Pi.

import { ask, tell } from './dialogs.js';

const relative = new Intl.RelativeTimeFormat('de', { numeric: 'auto' });
function ago(timestamp) {
  const seconds = (timestamp * 1000 - Date.now()) / 1000;
  for (const [unit, size] of [['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60]]) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return 'gerade eben';
}

const times = n => (n === 1 ? 'einmal' : `${n}×`);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
};

const BRAIN = '<svg class="brain" viewBox="0 0 24 24" aria-hidden="true"><path d="M9.6 4.2a3 3 0 0 0-5 2.3 3.1 3.1 0 0 0-1.4 5.2 3.1 3.1 0 0 0 1.6 4.9 3 3 0 0 0 4.8 2.9zM14.4 4.2a3 3 0 0 1 5 2.3 3.1 3.1 0 0 1 1.4 5.2 3.1 3.1 0 0 1-1.6 4.9 3 3 0 0 1-4.8 2.9zM9.6 9.2H7.8M14.4 9.2h1.8M9.6 14H7M14.4 14H17"/></svg>';
const brain = className => {
  const node = el('span', className);
  node.innerHTML = BRAIN;     // a fixed icon, no data
  return node;
};

/** A record sleeve for albums without cover art: vinyl grooves and the initials. */
function placeholder(album) {
  const sleeve = el('div', 'cf-placeholder');
  const initials = album.artist.split(/\s+/).map(w => w[0]).join('').slice(0, 3).toUpperCase();
  sleeve.append(el('span', null, initials));
  return sleeve;
}

/**
 * root: the collection card. onNeedsLogin: called when removing needs the admin
 * login (opens the settings dialog).
 */
export function createCollection(root, { onNeedsLogin } = {}) {
  const track = root.querySelector('#cf-track');
  const flow = root.querySelector('#coverflow');
  const details = root.querySelector('#cf-details');
  const empty = root.querySelector('#cf-empty');
  const totals = root.querySelector('#collection-totals');
  let albums = [], index = 0, current = null, items = [], editing = null;
  let playing = false;              // is the turntable playing right now (vs. paused, side ended)?
  const expanded = new Set();       // albums whose whole track list is shown
  const SHOWN = 5;

  function layout() {
    const size = parseFloat(getComputedStyle(flow).getPropertyValue('--cf-size')) || 180;
    items.forEach((item, i) => {
      const d = i - index, far = Math.abs(d), side = Math.sign(d);
      // centre flat and forward; neighbours turned towards it and stacked like sleeves on a shelf
      const x = d === 0 ? 0 : side * (size * 0.62 + (far - 1) * size * 0.3);
      item.style.transform = `translateX(${x}px) translateZ(${d === 0 ? 70 : -far * 30}px) rotateY(${-side * 58}deg)`;
      item.style.zIndex = String(100 - far);
      item.style.opacity = far > 6 ? '0' : '1';
      item.setAttribute('aria-selected', String(d === 0));
      item.tabIndex = -1;
    });
    renderDetails();
  }

  function renderDetails() {
    const album = albums[index];
    details.replaceChildren();
    if (!album) return;
    const head = el('div', 'cf-head');
    head.append(el('strong', 'cf-title', album.title));
    head.append(el('span', 'cf-artist', [album.artist, album.year].filter(Boolean).join(' · ')));
    details.append(head);

    const stats = el('p', 'cf-stats');
    stats.textContent = `${times(album.plays)} gespielt · zuletzt ${ago(album.last_played)}`;
    if (album.id === current && playing) stats.prepend(el('span', 'cf-live', 'läuft gerade'));
    details.append(stats);

    if (album.remembered) {
      const mem = el('p', 'cf-memory');
      mem.append(brain('cf-brain'), album.remembered === album.track_count
        ? (album.track_count === 1 ? ' Song im Gedächtnis' : ` Alle ${album.track_count} Songs im Gedächtnis`)
        : ` ${album.remembered} von ${album.track_count} Songs im Gedächtnis`);
      details.append(mem);
    }

    if (album.favorite?.plays > 1) {   // a favourite needs at least a second play
      const fav = el('p', 'cf-favorite');
      fav.append(el('span', 'cf-heart', '♥'), ' Lieblingslied: ', el('strong', null, album.favorite.title), ` · ${times(album.favorite.plays)}`);
      details.append(fav);
    }

    const list = el('ol', 'cf-tracks');
    const max = Math.max(...album.tracks.map(t => t.plays));
    const all = expanded.has(album.id);
    if (editing !== album.id) album.tracks.slice(0, all ? undefined : SHOWN).forEach(t => {
      const li = el('li');
      const title = el('span', 'cf-track-title', t.title);
      if (t.remembered) {
        const icon = brain('cf-brain');
        icon.title = 'Im Gedächtnis';
        title.prepend(icon);
      }
      li.append(title, el('span', 'cf-track-plays', times(t.plays)));
      const bar = el('i');
      bar.style.width = `${(t.plays / max) * 100}%`;
      li.append(bar);
      list.append(li);
    });
    details.append(list);
    if (editing !== album.id && album.tracks.length > SHOWN) {
      const more = el('button', 'cf-more', all ? 'Weniger anzeigen' : `Alle ${album.tracks.length} Songs anzeigen`);
      more.type = 'button';
      more.setAttribute('aria-expanded', String(all));
      more.addEventListener('click', () => {
        all ? expanded.delete(album.id) : expanded.add(album.id);
        renderDetails();
      });
      details.append(more);
    }

    const actions = el('div', 'cf-actions');
    const edit = el('button', 'ghost-button cf-remove', editing === album.id ? 'Fertig' : 'Bearbeiten');
    edit.type = 'button';
    edit.addEventListener('click', () => { editing = editing === album.id ? null : album.id; renderDetails(); });
    const remove = el('button', 'ghost-button cf-remove', 'Aus Sammlung entfernen');
    remove.type = 'button';
    remove.title = 'Zum Beispiel bei einer falsch erkannten Platte';
    remove.addEventListener('click', () => removeAlbum(album));
    actions.append(edit, remove);
    details.append(actions);
    if (editing === album.id) details.append(editor(album));
  }

  /** Rename the record, pick another cover, merge it into another one, or move single songs. */
  function editor(album) {
    const others = albums.filter(a => a.id !== album.id);
    const panel = el('div', 'cf-editor');

    const name = el('div', 'cf-edit-row');
    const title = el('input', 'cf-input');
    title.value = album.title;
    title.setAttribute('aria-label', 'Albumtitel');
    const year = el('input', 'cf-input cf-year');
    year.value = album.year ?? '';
    year.placeholder = 'Jahr';
    year.inputMode = 'numeric';
    year.setAttribute('aria-label', 'Jahr');
    const save = el('button', 'ghost-button', 'Umbenennen');
    save.type = 'button';
    save.addEventListener('click', () => rename(album, title.value, year.value));
    name.append(title, year, save);
    panel.append(name);

    const coverRow = el('div', 'cf-edit-row');
    const search = el('button', 'ghost-button', 'Cover suchen');
    search.type = 'button';
    const offers = el('div', 'cf-offers');
    search.addEventListener('click', () => findCovers(album, offers, search));
    coverRow.append(el('span', null, 'Falsches Cover?'), search);
    panel.append(coverRow, offers);

    const option = (a, label) => {
      const o = el('option', null, label ?? `${a.title} – ${a.artist}`);
      o.value = a.id;
      return o;
    };
    if (others.length) {
      const row = el('label', 'cf-edit-row');
      row.append(el('span', null, 'Ganze Platte zusammenführen mit'));
      const select = el('select');
      select.append(option({ id: '' }, 'Platte wählen …'), ...others.map(a => option(a)));
      const go = el('button', 'ghost-button', 'Zusammenführen');
      go.type = 'button';
      go.addEventListener('click', async () => {
        const target = albums.find(a => a.id === Number(select.value));
        if (!target) return;
        if (!await ask(`„${album.title}“ mit „${target.title}“ zusammenführen?`,
          `Alle Songs wandern nach „${target.title}“. Wiedergaben werden addiert, gelernte Songs bleiben im Gedächtnis, `
          + `und VINYL merkt sich den alten Namen für künftige Erkennungen.`, { ok: 'Zusammenführen' })) return;
        if (await send(`api/collection/${album.id}/merge`, { into: target.id })) { editing = null; await refresh(target.id); }
      });
      row.append(select, go);
      panel.append(row);
    }
    panel.append(el('p', 'cf-edit-hint', 'Einzelne Songs in eine andere Platte stecken:'));
    for (const song of album.tracks) {
      const row = el('label', 'cf-edit-row');
      row.append(el('span', 'cf-track-title', `${song.title} · ${times(song.plays)}`));
      const select = el('select');
      select.append(option(album, 'bleibt hier'), ...others.map(a => option(a)));
      select.addEventListener('change', async () => {
        const target = albums.find(a => a.id === Number(select.value));
        if (!target || target.id === album.id) return;
        const stay = album.tracks.length > 1 ? album.id : target.id;
        if (await send(`api/collection/tracks/${song.id}/move`, { album: target.id })) await refresh(stay);
        else select.value = album.id;
      });
      const drop = el('button', 'cf-drop', '×');
      drop.type = 'button';
      drop.title = 'Song löschen';
      drop.setAttribute('aria-label', `„${song.title}“ löschen`);
      drop.addEventListener('click', async () => {
        const last = album.tracks.length === 1;
        if (!await ask(`„${song.title}“ löschen?`,
          `${song.plays} gezählte Wiedergabe${song.plays === 1 ? '' : 'n'}`
          + `${song.remembered ? ' und das Gelernte im Gedächtnis' : ''} gehen verloren.`
          + `${last ? ` Es ist der letzte Song: Die Platte „${album.title}“ verschwindet damit.` : ''}`,
          { ok: 'Löschen', danger: true })) return;
        if (await send(`api/collection/tracks/${song.id}`, null, 'DELETE')) {
          if (last) editing = null;
          await refresh(last ? undefined : album.id);
        }
      });
      row.append(select, drop);
      panel.append(row);
    }
    return panel;
  }

  async function rename(album, title, year) {
    title = title.trim();
    if (!title) return;
    const r = await send(`api/collection/${album.id}`, { title, year: year.trim() }, 'PATCH');
    if (!r) return;
    const { id } = await r.json();
    if (id !== album.id) editing = null;     // merged into the record of that name
    await refresh(id);
  }

  /** Covers of records that contain these songs; picking one can also take over its title. */
  async function findCovers(album, box, button) {
    button.disabled = true;
    box.replaceChildren(el('p', 'cf-edit-hint', 'Suche bei Deezer und Apple Music …'));
    const r = await send(`api/collection/${album.id}/covers`, null, 'GET');
    button.disabled = false;
    if (!r) return box.replaceChildren();
    const { covers } = await r.json();
    if (!covers.length) return box.replaceChildren(el('p', 'cf-edit-hint', 'Nichts gefunden.'));
    box.replaceChildren(...covers.map((offer, i) => {
      const pick = el('button', 'cf-offer');
      pick.type = 'button';
      const img = el('img');
      img.src = offer.url;
      img.alt = '';
      img.loading = 'lazy';
      const caption = el('span', null, [offer.title, offer.year].filter(Boolean).join(' · '));
      pick.append(img, caption);
      if (offer.songs) pick.append(el('small', null, offer.songs === album.track_count
        ? (offer.songs === 1 ? 'enthält deinen Song' : `enthält alle ${offer.songs} Songs`)
        : `enthält ${offer.songs} von ${album.track_count} Songs`));
      pick.title = `Quelle: ${offer.source}`;
      pick.addEventListener('click', async () => {
        box.querySelectorAll('.cf-offer').forEach(b => { b.disabled = true; });
        if (!await send(`api/collection/${album.id}/cover`, { choice: i }, 'PUT')) {
          box.querySelectorAll('.cf-offer').forEach(b => { b.disabled = false; });
          return;
        }
        const differs = offer.title && offer.title.trim().toLowerCase() !== album.title.trim().toLowerCase();
        if (differs && await ask('Cover übernommen', `Soll die Platte auch „${offer.title}“${offer.year ? ` (${offer.year})` : ''} heißen?`,
                                 { ok: 'Umbenennen', cancel: 'Name behalten' })) {
          await rename(album, offer.title, offer.year ?? album.year ?? '');
        } else {
          await refresh(album.id);
        }
      });
      return pick;
    }));
  }

  async function send(url, body, method = 'POST') {
    const r = await fetch(url, {
      method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Vinyl': '1' },
      body: body == null ? undefined : JSON.stringify(body),
    });
    if (r.status === 401) {
      await needsLogin();
      return false;
    }
    if (!r.ok) { await tell('Das hat nicht geklappt', `Der Pi hat mit Fehler ${r.status} geantwortet.`); return false; }
    return r;
  }

  async function needsLogin() {
    if (await ask('Anmeldung nötig', 'Die Sammlung kann nur der Admin bearbeiten. Melde dich in den Einstellungen an.',
                  { ok: 'Anmelden' })) onNeedsLogin?.();
  }

  async function removeAlbum(album) {
    if (!await ask(`„${album.title}“ entfernen?`,
                   `Die Platte von ${album.artist} verschwindet aus der Sammlung, alle ${album.plays} gezählten Wiedergaben werden gelöscht.`,
                   { ok: 'Entfernen', danger: true })) return;
    const r = await fetch(`api/collection/${album.id}`, { method: 'DELETE', headers: { 'X-Vinyl': '1' }, credentials: 'same-origin' });
    if (r.status === 401) return needsLogin();
    if (!r.ok && r.status !== 404) return tell('Entfernen fehlgeschlagen', `Der Pi hat mit Fehler ${r.status} geantwortet.`);
    await refresh();
  }

  function go(to) {
    const next = Math.max(0, Math.min(albums.length - 1, to));
    if (next === index) return;
    index = next;
    layout();
  }

  function render() {
    track.replaceChildren();
    items = albums.map((album, i) => {
      const item = el('button', 'cf-item');
      item.type = 'button';
      item.setAttribute('role', 'option');
      item.setAttribute('aria-label', `${album.title} von ${album.artist}`);
      if (album.cover) {
        const img = el('img');
        img.src = album.cover;
        img.alt = '';
        img.loading = 'lazy';
        img.draggable = false;
        item.append(img);
      } else {
        item.append(placeholder(album));
      }
      item.classList.toggle('is-playing', album.id === current && playing);
      if (album.remembered) item.append(brain('cf-item-brain'));
      item.addEventListener('click', () => go(i));
      track.append(item);
      return item;
    });
    empty.hidden = albums.length > 0;
    flow.hidden = details.hidden = albums.length === 0;
    layout();
  }

  // ── input: buttons, keys, wheel, drag ──────────────────────────────────────
  root.querySelector('.cf-prev').addEventListener('click', () => go(index - 1));
  root.querySelector('.cf-next').addEventListener('click', () => go(index + 1));
  flow.addEventListener('keydown', e => {
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity }[e.key];
    if (step === undefined) return;
    e.preventDefault();
    go(Number.isFinite(step) ? index + step : step < 0 ? 0 : albums.length - 1);
  });
  let wheelLock = 0;
  flow.addEventListener('wheel', e => {
    const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0;
    if (!delta) return;              // vertical scrolling stays with the page
    e.preventDefault();
    if (performance.now() < wheelLock) return;
    wheelLock = performance.now() + 220;
    go(index + Math.sign(delta));
  }, { passive: false });
  let drag = null;
  flow.addEventListener('pointerdown', e => {
    if (e.target.closest('.cf-nav')) return;
    drag = { x: e.clientX, start: index };
  });
  flow.addEventListener('pointermove', e => {
    if (!drag) return;
    const steps = Math.round((drag.x - e.clientX) / 90);
    go(drag.start + steps);
  });
  const end = () => { drag = null; };
  flow.addEventListener('pointerup', end);
  flow.addEventListener('pointercancel', end);
  window.addEventListener('resize', layout);

  let lastSignature = '';
  async function refresh(focusId) {
    try {
      const data = await (await fetch('api/collection', { cache: 'no-store' })).json();
      const selected = albums[index]?.id;
      const playingChanged = data.current !== current;
      albums = data.albums;
      current = data.current;
      totals.textContent = data.totals.albums
        ? `${data.totals.albums} ${data.totals.albums === 1 ? 'Platte' : 'Platten'} · ${data.totals.plays} gespielte Songs`
        : '';
      // keep the selection, but jump to the record on the platter when it changes
      const focus = focusId ?? (playingChanged && current ? current : selected);
      index = Math.max(0, albums.findIndex(a => a.id === focus));
      const signature = JSON.stringify(data);
      if (signature !== lastSignature) {
        lastSignature = signature;
        render();
      }
    } catch { /* the Pi may be restarting; try again with the next song */ }
  }

  /** The turntable started or stopped: the "playing" marks follow it. */
  function setPlaying(next) {
    if (next === playing) return;
    playing = next;
    items.forEach((item, i) => item.classList.toggle('is-playing', albums[i]?.id === current && playing));
    renderDetails();
  }

  refresh();
  return { refresh, setPlaying };
}
