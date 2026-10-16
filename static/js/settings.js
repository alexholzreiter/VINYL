// Settings UI: admin login, recognition services, silence threshold, notifications.
import { gong, loadNotifyPrefs, saveNotifyPrefs, systemNotificationsAvailable } from './dashboard/notify.js';
import { t, locale, setLanguage } from './i18n.js';

const $ = sel => document.querySelector(sel);
const api = async (method, url, body) => {
  const r = await fetch(url, {
    method, headers: { 'Content-Type': 'application/json', 'X-Vinyl': '1' },
    body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin',
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || t('Error {status}', { status: r.status }));
  return data;
};

const PROVIDERS = {
  audd: {
    name: 'AudD', badge: t('300 requests free'),
    fields: [{ key: 'audd_token', label: t('API token'), secret: true }],
    help: t('Token at {link}. Recognises snippets from anywhere in a song.', { link: '<a href="https://dashboard.audd.io" target="_blank" rel="noopener">dashboard.audd.io</a>' }),
  },
  acrcloud: {
    name: 'ACRCloud', badge: t('trial'),
    fields: [
      { key: 'acrcloud_host', label: 'Host', placeholder: t('copy from the console, e.g. identify-eu-west-1.acrcloud.com') },
      { key: 'acrcloud_key', label: 'Access Key', secret: true },
      { key: 'acrcloud_secret', label: 'Access Secret', secret: true },
    ],
    help: t('Create an “Audio &amp; Video Recognition” project in the {link}.', { link: '<a href="https://console.acrcloud.com" target="_blank" rel="noopener">' + t('ACRCloud console') + '</a>' }),
  },
  acoustid: {
    name: 'AcoustID', badge: t('free · experimental'),
    fields: [{ key: 'acoustid_key', label: 'Application API Key', secret: true }],
    help: t('Free, open service – built for whole files, so it matches less often. Key at {link}.', { link: '<a href="https://acoustid.org/new-application" target="_blank" rel="noopener">acoustid.org/new-application</a>' }),
  },
};

/**
 * Wires up the settings UI from _settings_panel.html. Used by the /settings page
 * and by the dialog on the dashboard, where `isActive` says whether it's open.
 */
export function initSettings({ isActive = () => true } = {}) {
  let server = null;      // last settings from the server
  let draft = null;       // what the form currently shows
  const secretsDraft = {};   // newly typed keys
  const removals = new Set(); // saved keys the user chose to remove

  function showMessage(text, kind = 'ok') {
    const m = $('#message');
    m.textContent = text;
    m.dataset.kind = kind;
    m.hidden = false;
    clearTimeout(showMessage.timer);
    showMessage.timer = setTimeout(() => { m.hidden = true; }, 5000);
  }

  // ── auth ─────────────────────────────────────────────────────────────────────

  function renderAuth(state) {
    const setup = !state.has_password;
    $('#auth').hidden = false;
    $('#settings').hidden = true;
    $('#auth-title').textContent = setup ? t('Set the admin password') : t('Log in');
    $('#auth-hint').textContent = setup
      ? t('The first time, you set a password. Then nobody else on your network can change the settings.')
      : t('The settings are protected by a password.');
    $('#auth-repeat-row').hidden = !setup;
    $('#auth-repeat').required = setup;
    $('#auth-password').autocomplete = setup ? 'new-password' : 'current-password';
    $('#auth-submit').textContent = setup ? t('Set password') : t('Log in');
    $('#auth-form').dataset.mode = setup ? 'setup' : 'login';
    $('#auth-password').focus();
  }

  $('#auth-form').addEventListener('submit', async e => {
    e.preventDefault();
    const password = $('#auth-password').value;
    const setup = e.target.dataset.mode === 'setup';
    if (setup && password !== $('#auth-repeat').value) return showMessage(t('The passwords don’t match.'), 'error');
    try {
      render(await api('POST', setup ? 'api/auth/setup' : 'api/auth/login', { password }));
      e.target.reset();
    } catch (err) { showMessage(err.message, 'error'); }
  });

  // ── settings form ────────────────────────────────────────────────────────────

  function providerState(p, status, usage) {
    const meta = PROVIDERS[p.id];
    const missing = meta.fields.filter(f => !(f.secret ? server.settings.secrets[f.key] : server.settings[f.key])).map(f => f.label);
    const live = status.find(s => s.id === p.id);
    const parts = [];
    if (!p.enabled) parts.push(t('Off'));
    else if (missing.length) parts.push(t('Inactive – missing: {fields}', { fields: missing.join(', ') }));
    else if (live?.on_hold_until) {
      const until = new Date(live.on_hold_until * 1000).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' });
      parts.push(t('Paused until {time}', { time: until }) + (live.error ? ` – ${t(live.error)}` : ''));
    } else if (p.id === 'acoustid' && !server.fpcalc) parts.push(t('fpcalc is missing on the Pi (sudo apt install libchromaprint-tools)'));
    else parts.push(t('Ready'));
    parts.push(t('{n} requests this month', { n: usage[p.id] ?? 0 }));
    return parts.join(' · ');
  }

  function renderProviders() {
    const list = $('#providers');
    list.replaceChildren();
    draft.providers.forEach((p, index) => {
      const meta = PROVIDERS[p.id];
      const li = $('#provider-template').content.firstElementChild.cloneNode(true);
      li.dataset.enabled = p.enabled;
      li.querySelector('strong').textContent = meta.name;
      li.querySelector('.badge').textContent = meta.badge;
      li.querySelector('.provider-state').textContent = providerState(p, server.providers, server.settings.usage);
      li.querySelector('.provider-help').innerHTML = meta.help;
      const toggle = li.querySelector('.enabled');
      toggle.checked = p.enabled;
      toggle.setAttribute('aria-label', `${meta.name} aktiv`);
      toggle.addEventListener('change', () => { p.enabled = toggle.checked; changed(); renderProviders(); });
      const move = delta => {
        const [item] = draft.providers.splice(index, 1);
        draft.providers.splice(index + delta, 0, item);
        changed();
        renderProviders();
      };
      const up = li.querySelector('.up'), down = li.querySelector('.down');
      up.disabled = index === 0;
      down.disabled = index === draft.providers.length - 1;
      up.addEventListener('click', () => move(-1));
      down.addEventListener('click', () => move(1));

      const fields = li.querySelector('.provider-fields');
      for (const f of meta.fields) {
        const label = document.createElement('label');
        label.className = 'field';
        const saved = f.secret ? server.settings.secrets[f.key] : null;
        label.innerHTML = `<span>${f.label}</span>`;
        const row = document.createElement('div');
        row.className = 'row';
        const input = document.createElement('input');
        input.type = f.secret ? 'password' : 'text';
        input.autocomplete = 'off';
        input.spellcheck = false;
        if (f.secret) {
          input.placeholder = saved ? t('saved {value} – leave empty to keep', { value: saved }) : t('not set yet');
          input.value = secretsDraft[f.key] ?? '';
          input.addEventListener('input', () => { secretsDraft[f.key] = input.value; removals.delete(f.key); changed(); });
        } else {
          input.placeholder = f.placeholder ?? '';
          input.value = draft[f.key] ?? '';
          input.addEventListener('input', () => { draft[f.key] = input.value; changed(); });
        }
        row.append(input);
        if (f.secret && saved) {
          const remove = document.createElement('button');
          remove.type = 'button';
          remove.className = 'ghost-button';
          remove.textContent = removals.has(f.key) ? t('Will be removed') : t('Remove');
          remove.disabled = removals.has(f.key);
          remove.addEventListener('click', () => {
            removals.add(f.key);
            delete secretsDraft[f.key];
            changed();
            renderProviders();
          });
          row.append(remove);
        }
        label.append(row);
        fields.append(label);
      }
      list.append(li);
    });
  }

  function renderSilence() {
    const v = Number(draft.silence_db);
    $('#silence_db').value = v;
    $('#silence-value').textContent = `${v.toFixed(1)} dBFS`;
    $('#level-mark').style.left = `${toPct(v)}%`;
  }
  const toPct = db => Math.max(0, Math.min(100, (db + 70) / 50 * 100));

  function render(state) {
    if (!state.authenticated) return renderAuth(state);
    server = state;
    $('#auth').hidden = true;
    $('#settings').hidden = false;
    if (!draft) resetDraft();
    renderProviders();
    renderSilence();
    const memoryStats = $('#memory-stats');
    memoryStats.hidden = !state.memory;
    if (state.memory) {
      const n = state.memory.songs;
      memoryStats.textContent = n
        ? (n === 1 ? t('Memory: 1 song learned.') : t('Memory: {n} songs learned.', { n })) + ' ' + t('It is always asked first, free and without internet.')
        : t('Memory: still empty. Every song recognised for sure is learned and recognised for free next time.');
    }
    $('#station').value = draft.station ?? '';
    $('#auto_return').checked = draft.auto_return;
    $('#side_end_seconds').value = String(draft.side_end_seconds);
    updateLevel(state.level, state.source);
  }

  function resetDraft() {
    const s = server.settings;
    draft = { providers: structuredClone(s.providers), silence_db: s.silence_db, station: s.station, acrcloud_host: s.acrcloud_host, auto_return: Boolean(s.auto_return), side_end_seconds: s.side_end_seconds ?? 120 };
    for (const k of Object.keys(secretsDraft)) delete secretsDraft[k];
    removals.clear();
    $('#savebar').hidden = true;
  }

  function changed() { $('#savebar').hidden = false; }

  $('#silence_db').addEventListener('input', e => { draft.silence_db = Number(e.target.value); renderSilence(); changed(); });
  $('#station').addEventListener('input', e => { draft.station = e.target.value; changed(); });
  $('#auto_return').addEventListener('change', e => { draft.auto_return = e.target.checked; changed(); });
  $('#side_end_seconds').addEventListener('change', e => { draft.side_end_seconds = Number(e.target.value); changed(); });
  $('#discard').addEventListener('click', () => { resetDraft(); render(server); });

  $('#settings').addEventListener('submit', async e => {
    e.preventDefault();
    const body = { ...draft };
    // an empty field keeps the saved key; only "Entfernen" deletes it
    for (const [k, v] of Object.entries(secretsDraft)) if (v.trim()) body[k] = v.trim();
    for (const k of removals) body[k] = '';
    try {
      draft = null;
      render(await api('PUT', 'api/settings', body));
      showMessage(t('Saved. The changes apply right away.'));
    } catch (err) { showMessage(err.message, 'error'); }
  });

  $('#pw-change').addEventListener('click', async () => {
    try {
      render(await api('POST', 'api/auth/password', { current: $('#pw-current').value, new: $('#pw-new').value }));
      $('#pw-current').value = $('#pw-new').value = '';
      showMessage(t('Password changed. Other devices are logged out now.'));
    } catch (err) { showMessage(err.message, 'error'); }
  });
  $('#logout').addEventListener('click', async () => { draft = null; render(await api('POST', 'api/auth/logout')); });

  // ── live level for calibration ───────────────────────────────────────────────

  const SOURCE_TEXT = { music: t('Music'), paused: t('Paused'), side_end: t('Side ended'), offline: t('No stream'), starting: t('Starting …') };
  let lastLevel = null;
  function updateLevel(level, source) {
    lastLevel = level;
    $('#level-now').textContent = level == null ? '—' : `${level.toFixed(1)} dBFS`;
    $('#level-fill').style.width = `${level == null ? 0 : toPct(level)}%`;
    $('#source-now').textContent = SOURCE_TEXT[source] ?? '—';
  }
  $('#calibrate').addEventListener('click', () => {
    if (lastLevel == null) return showMessage(t('No level measured yet.'), 'error');
    draft.silence_db = Math.round((lastLevel + 6) * 2) / 2;
    renderSilence();
    changed();
  });
  setInterval(async () => {
    if (!isActive() || $('#settings').hidden || document.hidden) return;
    try {
      const s = await (await fetch('api/status', { cache: 'no-store' })).json();
      updateLevel(s.turntable?.level, s.turntable?.source);
    } catch { /* the Pi may be restarting */ }
  }, 1000);

  // ── notifications (stored per device) ────────────────────────────────────────

  const prefs = loadNotifyPrefs();
  $('#notify-sound').checked = prefs.sound;
  $('#notify-system').checked = prefs.system && systemNotificationsAvailable();
  if (!systemNotificationsAvailable()) {
    $('#notify-system').disabled = true;
    $('#notify-system-hint').textContent = t('Needs a secure connection (HTTPS). Browsers don’t allow it over http:// at home – the note and the chime still work.');
  }
  $('#notify-sound').addEventListener('change', e => saveNotifyPrefs({ ...loadNotifyPrefs(), sound: e.target.checked }));
  $('#test-gong').addEventListener('click', async () => {
    if (!(await gong())) showMessage(t('The browser doesn’t allow sound here.'), 'error');
  });
  $('#notify-system').addEventListener('change', async e => {
    let on = e.target.checked;
    if (on && Notification.permission !== 'granted') on = (await Notification.requestPermission()) === 'granted';
    e.target.checked = on;
    saveNotifyPrefs({ ...loadNotifyPrefs(), system: on });
  });

  // language of this browser (a cookie the server reads)
  const chosen = document.cookie.match(/(?:^|; )vinyl_lang=(\w+)/)?.[1] ?? 'auto';
  $('#language').value = chosen;
  $('#language').addEventListener('change', e => setLanguage(e.target.value));

  const refresh = () => api('GET', 'api/settings').then(render).catch(err => showMessage(err.message, 'error'));
  refresh();

  return {
    /** true while the form has changes that were not saved */
    isDirty: () => !$('#settings').hidden && !$('#savebar').hidden,
    discard: () => { if (server) { resetDraft(); render(server); } },
    refresh,
  };
}
