// "Deine Plattensammlung": every recognised record in a coverflow, with play counts
// and the favourite song. Data comes from /api/collection and lives on the Pi.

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
  let albums = [], index = 0, current = null, items = [];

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
    if (album.id === current) stats.prepend(el('span', 'cf-live', 'läuft gerade'));
    details.append(stats);

    if (album.favorite?.plays > 1) {   // a favourite needs at least a second play
      const fav = el('p', 'cf-favorite');
      fav.append(el('span', 'cf-heart', '♥'), ' Lieblingslied: ', el('strong', null, album.favorite.title), ` · ${times(album.favorite.plays)}`);
      details.append(fav);
    }

    const list = el('ol', 'cf-tracks');
    const max = Math.max(...album.tracks.map(t => t.plays));
    album.tracks.slice(0, 5).forEach(t => {
      const li = el('li');
      li.append(el('span', 'cf-track-title', t.title), el('span', 'cf-track-plays', times(t.plays)));
      const bar = el('i');
      bar.style.width = `${(t.plays / max) * 100}%`;
      li.append(bar);
      list.append(li);
    });
    details.append(list);

    const remove = el('button', 'ghost-button cf-remove', 'Aus Sammlung entfernen');
    remove.type = 'button';
    remove.title = 'Zum Beispiel bei einer falsch erkannten Platte';
    remove.addEventListener('click', () => removeAlbum(album));
    details.append(remove);
  }

  async function removeAlbum(album) {
    if (!confirm(`„${album.title}“ von ${album.artist} aus der Sammlung entfernen?\nAlle ${album.plays} gezählten Wiedergaben werden gelöscht.`)) return;
    const r = await fetch(`api/collection/${album.id}`, { method: 'DELETE', headers: { 'X-Vinyl': '1' }, credentials: 'same-origin' });
    if (r.status === 401) {
      alert('Zum Entfernen bitte in den Einstellungen anmelden.');
      onNeedsLogin?.();
      return;
    }
    if (!r.ok && r.status !== 404) return alert(`Entfernen fehlgeschlagen (${r.status}).`);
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
      if (album.id === current) item.classList.add('is-playing');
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
  async function refresh() {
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
      const focus = playingChanged && current ? current : selected;
      index = Math.max(0, albums.findIndex(a => a.id === focus));
      const signature = JSON.stringify(data);
      if (signature !== lastSignature) {
        lastSignature = signature;
        render();
      }
    } catch { /* the Pi may be restarting; try again with the next song */ }
  }

  refresh();
  return { refresh };
}
