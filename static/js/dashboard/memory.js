// "Gedächtnis": every song VINYL has learned, how much of it is known, and a file
// to take the memory along (backup, or another VINYL). Data: /api/memory.

import { ask } from './dialogs.js';
import { t, lang } from '../i18n.js';

const relative = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' });
function ago(timestamp) {
  const seconds = (timestamp * 1000 - Date.now()) / 1000;
  for (const [unit, size] of [['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60]]) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return t('just now');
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
  const chips = [...dialog.querySelectorAll('#memory-filter .chip')];
  let view = 'all';      // all | complete | partial | missing
  chips.forEach(chip => chip.addEventListener('click', () => {
    view = chip.dataset.filter;
    chips.forEach(c => c.setAttribute('aria-pressed', String(c === chip)));
    filter();
  }));
  // "a tout le monde" finds "À tout le monde"
  const plain = text => (text ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

  function filter() {
    const words = plain(search.value).split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const li of list.children) {
      const hit = (view === 'all' || li.dataset.state === view) && words.every(word => li.dataset.search.includes(word));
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
      say(t('Please log in in the settings for this.'), 'error');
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
      summary.textContent = t('The memory cannot be reached right now.');
      return;
    }
    const songs = data.songs ?? [], missing = data.unlearned ?? [];
    const complete = songs.filter(s => s.complete).length;
    const counts = { all: songs.length + missing.length, complete, partial: songs.length - complete, missing: missing.length };
    chips.forEach(chip => { chip.lastElementChild.textContent = counts[chip.dataset.filter]; });
    summary.textContent = songs.length
      ? (songs.length === 1 ? t('1 song learned') : t('{n} songs learned', { n: songs.length }))
        + ' · ' + t('{n} complete', { n: complete })
        + (songs.length - complete ? ' · ' + t('{n} partly', { n: songs.length - complete }) : '')
      : '';
    empty.hidden = songs.length > 0;
    $('#memory-export').disabled = songs.length === 0;
    search.hidden = songs.length + missing.length < 2;
    list.replaceChildren(...songs.map(row), ...missing.map(unlearnedRow));
    filter();
  }

  function row(song) {
    const li = el('li', 'memory-song');
    li.dataset.complete = String(song.complete);
    li.dataset.state = song.complete ? 'complete' : 'partial';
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
      ? t('complete · {ago}', { ago: ago(song.learned_at) })
      : t('{percent} · the rest the next time it plays', { percent: percent(song.share) })));
    text.append(progress);
    const forget = el('button', 'cf-drop', '×');
    forget.type = 'button';
    forget.title = t('Forget');
    forget.setAttribute('aria-label', t('Forget “{title}”', { title: song.title }));
    forget.addEventListener('click', async () => {
      if (!await ask(t('Forget “{title}”?', { title: song.title }),
                     t('The song stays in the collection. VINYL learns it again the next time it recognises it.'),
                     { ok: t('Forget'), danger: true })) return;
      const r = await call(`api/memory/${song.id}`, { method: 'DELETE' });
      if (r?.ok) { await load(); onChange?.(); }
    });
    li.append(art, text, forget);
    return li;
  }

  /** A song of the collection the memory doesn't know yet. */
  function unlearnedRow(song) {
    const li = el('li', 'memory-song');
    li.dataset.state = 'missing';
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
    const empty = el('i');
    empty.style.width = '0';
    bar.append(empty);
    progress.append(bar, el('span', null, t('not learned yet · next time it is recognised for sure')));
    text.append(progress);
    li.append(art, text, el('span'));
    return li;
  }

  $('#memory-export').addEventListener('click', async () => {
    const r = await call('api/memory/export');
    if (!r) return;
    if (!r.ok) return say(t('Export failed ({status}).', { status: r.status }), 'error');
    const name = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? 'vinyl-memory.json';
    const url = URL.createObjectURL(await r.blob());
    const link = el('a');
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    say(t('Exported: {name}. The file holds fingerprints and covers, no music.', { name }));
  });

  $('#memory-import').addEventListener('click', () => file.click());
  file.addEventListener('change', async () => {
    const chosen = file.files?.[0];
    file.value = '';
    if (!chosen) return;
    say(t('Importing …'));
    const r = await call('api/memory/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: await chosen.text(),
    });
    if (!r) return;
    const result = await r.json().catch(() => ({}));
    if (!r.ok) return say(result.error ?? t('Import failed ({status}).', { status: r.status }), 'error');
    const parts = [];
    if (result.learned) parts.push(t('{n} newly learned', { n: result.learned }));
    if (result.extended) parts.push(t('{n} completed', { n: result.extended }));
    if (result.skipped) parts.push(t('{n} already known', { n: result.skipped }));
    say(t('Import done: {result}.', { result: parts.join(', ') || t('nothing new') }));
    await load();
    onChange?.();
  });

  return {
    open() {
      say('');
      search.value = '';
      view = 'all';
      chips.forEach(c => c.setAttribute('aria-pressed', String(c.dataset.filter === 'all')));
      load();
      dialog.showModal();
    },
  };
}
