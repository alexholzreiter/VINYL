import { createPlayer } from './dashboard/player.js';
import { createVuMeter } from './dashboard/vu.js';
import { startStatusPolling } from './dashboard/status.js';

const $ = sel => document.querySelector(sel);

// ── player ───────────────────────────────────────────────────────────────────
const playButton = $('#play');
const playerStatus = $('#player-status');
let turntable = null;

const messages = { loading: 'Verbinde …', playing: 'Live verbunden', paused: 'Bereit', error: 'Fehler' };
const player = createPlayer($('#audio'), {
  onState(state, detail) {
    document.body.dataset.player = state;
    playButton.setAttribute('aria-pressed', String(state === 'playing' || state === 'loading'));
    playButton.setAttribute('aria-label', state === 'playing' ? 'Stream pausieren' : 'Stream abspielen');
    playerStatus.textContent = state === 'error' ? `${messages.error}: ${detail}` : messages[state];
    turntable?.setPlaying(state === 'playing' || state === 'loading');
  },
});
playButton.addEventListener('click', () => player.toggle());
$('#volume').addEventListener('input', e => player.setVolume(Number(e.target.value)));

// ── VU meters ────────────────────────────────────────────────────────────────
const meters = [createVuMeter($('#vu-left'), 'L'), createVuMeter($('#vu-right'), 'R')];
let lastFrame = performance.now();
(function animateMeters(now) {
  const dt = Math.min(0.05, (now - lastFrame) / 1000);
  lastFrame = now;
  const levels = player.levels();
  meters.forEach((m, i) => m.update(levels?.[i].rms ?? 0, levels?.[i].peak ?? 0, dt, now));
  requestAnimationFrame(animateMeters);
})(lastFrame);

// ── status & now playing ─────────────────────────────────────────────────────
const badge = $('#on-air');
const recognitionChip = $('#recognition');
const coverWrap = $('#np-cover-wrap'), coverImg = $('#np-cover');
const label = { subtitle: null, image: null };
let coverUrl = null;

const recognitionText = {
  listening: 'Titelerkennung hört mit',
  identifying: 'Erkenne Titel …',
  offline: 'Titelerkennung wartet auf den Stream',
  starting: 'Titelerkennung startet …',
};

async function showCover(url) {
  if (url === coverUrl) return;
  coverUrl = url;
  if (!url) {
    coverWrap.hidden = true;
    label.image = null;
    turntable?.setLabel(label);
    return;
  }
  const img = new Image();
  img.src = url;
  try { await img.decode(); } catch { return; }
  if (url !== coverUrl) return;   // a newer track arrived while loading
  coverImg.src = url;
  coverWrap.hidden = false;
  label.image = img;
  turntable?.setLabel(label);
}

startStatusPolling({
  onUpdate(s) {
    const live = Boolean(s?.stream);
    badge.dataset.live = s ? live : 'error';
    badge.lastChild.textContent = s ? (live ? 'On Air' : 'Offline') : 'Keine Verbindung';

    const r = s?.recognition, track = r?.track;
    $('#now-title').textContent = track?.title || s?.title || (live ? 'Live vom Plattenspieler' : 'Gerade läuft nichts');
    $('#now-meta').textContent = track ? [track.artist, track.album, track.year].filter(Boolean).join(' · ') : '';
    showCover(track?.cover ?? null);

    const state = r && r.state !== 'off' ? (r.error ? 'error' : r.state) : null;
    recognitionChip.hidden = !state;
    if (state) {
      recognitionChip.dataset.state = state;
      recognitionChip.textContent = state === 'error' ? `Titelerkennung: ${r.error}`
        : track && state === 'listening' ? `Erkannt über ${track.provider}` : recognitionText[state] ?? '';
    }

    if (s && s.station !== label.subtitle) {
      label.subtitle = s.station;
      turntable?.setLabel(label);
    }
  },
});

// ── clock ────────────────────────────────────────────────────────────────────
const clock = $('#clock');
const tickClock = () => {
  clock.textContent = new Date().toLocaleString('de-AT', { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
};
tickClock();
setInterval(tickClock, 10000);

// ── 3D turntable (loaded last; the dashboard works without WebGL) ────────────
const stage = $('#stage');
import('./turntable/index.js')
  .then(({ createTurntable }) => {
    turntable = createTurntable(stage, { stationName: 'VINYL', onToggle: () => player.toggle() });
    if (label.subtitle || label.image) turntable.setLabel(label);
    turntable.setPlaying(player.playing);
    stage.dataset.ready = 'true';
    $('#closeup').addEventListener('click', () => turntable.toggleCloseup());
    stage.addEventListener('keydown', e => {
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); player.toggle(); }
    });
  })
  .catch(err => {
    console.error(err);
    stage.dataset.ready = 'failed';
    $('#stage-message').textContent = '3D-Ansicht nicht verfügbar – der Stream funktioniert trotzdem.';
  });
