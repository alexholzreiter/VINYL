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

// ── status ───────────────────────────────────────────────────────────────────
const badge = $('#on-air');
let lastStation = null;
startStatusPolling({
  onUpdate(s) {
    const live = Boolean(s?.stream);
    badge.dataset.live = s ? live : 'error';
    badge.lastChild.textContent = s ? (live ? 'On Air' : 'Offline') : 'Keine Verbindung';
    $('#now-title').textContent = s?.title || (live ? 'Live vom Plattenspieler' : 'Gerade läuft nichts');
    if (s && s.station !== lastStation) {
      lastStation = s.station;
      turntable?.setLabel({ subtitle: s.station });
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
    if (lastStation) turntable.setLabel({ subtitle: lastStation });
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
