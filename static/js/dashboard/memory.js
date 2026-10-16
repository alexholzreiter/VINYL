// "Gedächtnis": every song VINYL has learned, how much of it is known, and a file
// to take the memory along (backup, or another VINYL). Data: /api/memory.

import { ask } from './dialogs.js';

const relative = new Intl.RelativeTimeFormat('de', { numeric: 'auto' });
function ago(timestamp) {
  const seconds = (timestamp * 1000 - Date.now()) / 1000;
  for (const [unit, size] of [['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60]]) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return 'gerade eben';
}

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
};
const percent = share => `${Math.round(share * 100)} %`;

/**
 * dialog: the <dialog>; onNeedsLogin: opens the settings to log in;
 * onChange: called after the memory changed (import, forget).
 */
export function createMemoryPanel(dialog, { onNeedsLogin, onChange } = {}) {
  const $ = selector => dialog.querySelector(selector);
  const list = $('#memory-list'), summary = $('#memory-summary'), empty = $('#memory-empty');
  const message = $('#memory-message'), file = $('#memory-file');
  const search = $('#memory-search'), nothing = $('#memory-nothing');
  // "a tout le monde" finds "À tout le monde"
  const plain = text => (text ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

  function filter() {
    const words = plain(search.value).split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const li of list.children) {
      const hit = words.every(word => li.dataset.search.includes(word));
      li.hidden = !hit;
      shown += hit;
    }
    nothing.hidden = !list.children.length || shown > 0;
  }
  search.addEventListener('input', filter);

  function say(text, kind = 'ok') {
    message.textContent = text;
    message.dataset.kind = kind;
    message.hidden = !text;
  }

  async function call(url, options = {}) {
    const r = await fetch(url, { credentials: 'same-origin', ...options, headers: { 'X-Vinyl': '1', ...options.headers } });
    if (r.status === 401) {
      say('Dafür bitte in den Einstellungen anmelden.', 'error');
      dialog.close();
      onNeedsLogin?.();
      return null;
    }
    return r;
  }

  async function load() {
    let data;
    try {
      data = await (await fetch('api/memory', { cache: 'no-store' })).json();
    } catch {
      summary.textContent = 'Das Gedächtnis ist gerade nicht erreichbar.';
      return;
    }
    const songs = data.songs ?? [];
    const complete = songs.filter(s => s.complete).length;
    summary.textContent = songs.length
      ? `${songs.length} ${songs.length === 1 ? 'Song' : 'Songs'} gelernt · ${complete} komplett`
        + (songs.length - complete ? ` · ${songs.length - complete} teilweise` : '')
      : '';
    empty.hidden = songs.length > 0;
    $('#memory-export').disabled = songs.length === 0;
    search.hidden = songs.length < 2;
    list.replaceChildren(...songs.map(row));
    filter();
  }

  function row(song) {
    const li = el('li', 'memory-song');
    li.dataset.complete = String(song.complete);
    li.dataset.search = plain([song.title, song.artist, song.album].join(' '));
    const art = el('div', 'memory-cover');
    if (song.cover) {
      const img = el('img');
      img.src = song.cover;
      img.alt = '';
      img.loading = 'lazy';
      art.append(img);
    }
    const text = el('div', 'memory-text');
    text.append(el('strong', null, song.title),
                el('span', 'muted', [song.artist, song.album].filter(Boolean).join(' · ')));
    const progress = el('div', 'memory-progress');
    const bar = el('div', 'memory-bar');
    const fill = el('i');
    fill.style.width = percent(song.share);
    bar.append(fill);
    progress.append(bar, el('span', null, song.complete
      ? `komplett · ${ago(song.learned_at)}`
      : `${percent(song.share)} · den Rest beim nächsten Abspielen`));
    text.append(progress);
    const forget = el('button', 'cf-drop', '×');
    forget.type = 'button';
    forget.title = 'Vergessen';
    forget.setAttribute('aria-label', `„${song.title}“ vergessen`);
    forget.addEventListener('click', async () => {
      if (!await ask(`„${song.title}“ vergessen?`,
                     'Der Song bleibt in der Sammlung. VINYL lernt ihn beim nächsten Erkennen neu.',
                     { ok: 'Vergessen', danger: true })) return;
      const r = await call(`api/memory/${song.id}`, { method: 'DELETE' });
      if (r?.ok) { await load(); onChange?.(); }
    });
    li.append(art, text, forget);
    return li;
  }

  $('#memory-export').addEventListener('click', async () => {
    const r = await call('api/memory/export');
    if (!r) return;
    if (!r.ok) return say(`Export fehlgeschlagen (${r.status}).`, 'error');
    const name = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? 'vinyl-gedaechtnis.json';
    const url = URL.createObjectURL(await r.blob());
    const link = el('a');
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    say(`Exportiert: ${name}. Die Datei enthält Fingerabdrücke und Cover, keine Musik.`);
  });

  $('#memory-import').addEventListener('click', () => file.click());
  file.addEventListener('change', async () => {
    const chosen = file.files?.[0];
    file.value = '';
    if (!chosen) return;
    say('Importiere …');
    const r = await call('api/memory/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: await chosen.text(),
    });
    if (!r) return;
    const result = await r.json().catch(() => ({}));
    if (!r.ok) return say(result.error ?? `Import fehlgeschlagen (${r.status}).`, 'error');
    const parts = [];
    if (result.learned) parts.push(`${result.learned} neu gelernt`);
    if (result.extended) parts.push(`${result.extended} ergänzt`);
    if (result.skipped) parts.push(`${result.skipped} schon bekannt`);
    say(`Import fertig: ${parts.join(', ') || 'nichts Neues'}.`);
    await load();
    onChange?.();
  });

  return {
    open() {
      say('');
      search.value = '';
      load();
      dialog.showModal();
    },
  };
}
