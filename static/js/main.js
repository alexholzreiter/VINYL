import { createPlayer } from './dashboard/player.js';
import { createVuMeter } from './dashboard/vu.js';
import { startStatusPolling } from './dashboard/status.js';
import { announceSideEnd } from './dashboard/notify.js';
import { createCollection } from './dashboard/collection.js';
import { createMemoryPanel } from './dashboard/memory.js';
import { ask } from './dashboard/dialogs.js';

const $ = sel => document.querySelector(sel);

// ── player ───────────────────────────────────────────────────────────────────
const playButton = $('#play');
const playerStatus = $('#player-status');
let turntable = null;
const stage = $('#stage');
let source = 'starting';   // what the real turntable does, as heard by the Pi
let flipped = false;       // "Platte gewendet" clicked; the Pi may still hear the run-out for a moment
let runoutRpm = null;      // set when the side end was heard in the run-out groove (not an auto-return)

/**
 * The 3D deck stays at rest until this browser plays the stream. While playing it
 * mirrors the real turntable when the Pi can tell what it is doing (music, pause,
 * side end); without that (no ffmpeg, stream offline) it simply plays.
 */
function syncTurntable() {
  if (!player.playing) return turntable?.setMode('stop');
  const real = flipped ? 'music' : source;
  // after an auto-return the real arm is back on its rest, so the 3D arm goes there too
  const sideEnd = runoutRpm ? 'side_end' : 'stop';
  turntable?.setMode({ music: 'play', paused: 'stop', side_end: sideEnd }[real] ?? 'play');
}

const messages = { loading: 'Verbinde …', playing: 'Live verbunden', paused: 'Bereit', error: 'Fehler' };
const player = createPlayer($('#audio'), {
  onState(state, detail) {
    document.body.dataset.player = state;
    playButton.setAttribute('aria-pressed', String(state === 'playing' || state === 'loading'));
    playButton.setAttribute('aria-label', state === 'playing' ? 'Stream pausieren' : 'Stream abspielen');
    playerStatus.textContent = state === 'error' ? `${messages.error}: ${detail}` : detail ? `${detail} …` : messages[state];
    syncTurntable();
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
const memoryBadge = $('#memory'), memoryText = $('#memory-text');
let lastLearned = null, learnedUntil = 0;
const coverWrap = $('#np-cover-wrap'), coverImg = $('#np-cover');
const label = { subtitle: null, image: null };
let coverUrl = null;

const idleText = {
  paused: 'Erkennung pausiert – Plattenspieler steht',
  side_end: 'Erkennung pausiert – Seite zu Ende',
  offline: 'Erkennung wartet auf den Stream',
  starting: 'Erkennung startet …',
};
const sideEndBanner = $('#side-end');
$('#side-end-later').addEventListener('click', () => { sideEndBanner.hidden = true; });
$('#side-end-flip').addEventListener('click', () => {
  sideEndBanner.hidden = true;
  flipped = true;            // until the Pi itself hears something other than the run-out
  turntable?.flipRecord();   // the deck turns the record over and continues on the new side
  syncTurntable();
  document.title = `VINYL · ${label.subtitle ?? ''}`;
});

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

const collection = createCollection(document.querySelector('.collection'), {
  onNeedsLogin: () => openSettings(),
});
let lastRecognised = null;

// a new version on the Pi: reload when nothing is playing, otherwise offer it
let version = null;
function checkVersion(next) {
  if (!next) return;
  if (version && next !== version) {
    if (!player.playing) location.reload();
    else $('#update-hint').hidden = false;
  }
  version ??= next;
}
$('#update-reload').addEventListener('click', () => location.reload());

startStatusPolling({
  onUpdate(s) {
    checkVersion(s?.version);
    const live = Boolean(s?.stream);
    badge.dataset.live = s ? live : 'error';
    badge.lastChild.textContent = s ? (live ? 'On Air' : 'Offline') : 'Keine Verbindung';

    const r = s?.recognition, track = r?.track;
    const playing = (s?.turntable?.source ?? 'music') === 'music';
    // the last recognised song is no longer the one playing: a new song started or it must have ended
    const newSong = Boolean(track && !track.current && playing);
    const describe = t => [t.artist, t.album, t.year].filter(Boolean).join(' · ');
    if (newSong) {
      $('#now-title').textContent = r.state === 'identifying' ? 'Titel wird erkannt …' : 'Neuer Titel';
      $('#now-meta').textContent = `Zuletzt erkannt: ${track.title} · ${track.artist}`;
    } else {
      $('#now-title').textContent = track?.title || s?.title || (live ? 'Live vom Plattenspieler' : 'Gerade läuft nichts');
      $('#now-meta').textContent = track ? (track.current ? describe(track) : `Zuletzt gespielt · ${describe(track)}`) : '';
    }
    coverWrap.classList.toggle('is-stale', newSong);
    showCover(track?.cover ?? null);   // the record on the platter is most likely still the same album
    // a newly recognised song has just been added to the collection
    if (track && track.recognized_at !== lastRecognised) {
      if (lastRecognised !== null) collection.refresh();
      lastRecognised = track.recognized_at;
    }
    // music-video caption during the camera tour
    $('#caption-artist').textContent = track?.artist ?? s?.station ?? '';
    $('#caption-title').textContent = (newSong ? track.album : track?.title) ?? (live ? 'Live vom Plattenspieler' : '');
    $('#caption').classList.toggle('show', Boolean(track || live));

    const previous = source;
    source = s?.turntable?.source ?? 'offline';
    collection.setPlaying(source === 'music' && !flipped);
    runoutRpm = s?.turntable?.rpm ?? null;
    if (flipped && source !== 'side_end') flipped = false;
    if (source !== previous) {
      syncTurntable();
      if (source === 'side_end') {
        const how = runoutRpm
          ? `Die Nadel dreht in der Auslaufrille (${runoutRpm === 45 ? '45' : '33⅓'}).`
          : 'Der Tonarm ist am Ende der Seite zurückgefahren.';
        $('#side-end-text').textContent = track
          ? `Zuletzt lief „${track.title}“ von ${track.artist}. ${how}`
          : `${how} Zeit zum Umdrehen.`;
        sideEndBanner.hidden = false;
        if (previous !== 'starting') announceSideEnd(track);
      } else {
        sideEndBanner.hidden = true;
      }
    }
    document.title = source === 'side_end' && !flipped ? '● Seite zu Ende · VINYL' : `VINYL · ${s?.station ?? ''}`;

    const state = r && r.state !== 'off' ? (r.error ? 'error' : r.state) : null;
    recognitionChip.hidden = !state;
    if (state) {
      recognitionChip.dataset.state = state === 'idle' ? 'paused' : state;
      recognitionChip.textContent =
        state === 'error' ? `Titelerkennung: ${r.error}`
        : state === 'identifying' ? 'Erkenne Titel …'
        : state === 'idle' ? idleText[flipped ? 'paused' : source] ?? 'Erkennung pausiert'
        : newSong ? 'Neuer Titel – noch nicht erkannt'
        : track?.current ? (track.provider === 'Gedächtnis' ? 'Erkannt ohne Online-Dienst – kostenlos' : `Erkannt über ${track.provider}`)
        : 'Erkennung hört mit';
    }
    showMemory(r?.memory, track, newSong);

    if (s && s.station !== label.subtitle) {
      label.subtitle = s.station;
      turntable?.setLabel(label);
    }
  },
});

// ── song memory: learning a song, or recognising it from VINYL's own memory ──
function showMemory(memory, track, newSong) {
  const learned = memory?.last_learned;
  if (learned && learned.at !== lastLearned) {
    // only fresh news: not the song learned before this page was opened
    if (lastLearned !== null || Date.now() / 1000 - learned.at < 60) {
      learnedUntil = Date.now() + 12000;
      collection.refresh();
    }
    lastLearned = learned.at;
  }
  lastLearned ??= 0;
  const current = Boolean(track?.current && !newSong);
  const local = current && track.provider === 'Gedächtnis';
  const state = Date.now() < learnedUntil ? 'learned'
    : local ? 'local'
    : current && memory?.state === 'learning' ? 'learning'
    : current && memory?.state === 'partial' ? 'partial'
    : current && memory?.state === 'known' ? 'known'
    : null;
  memoryBadge.hidden = !state;
  coverWrap.classList.toggle('is-local', local);
  if (!state) return;
  memoryBadge.dataset.state = state;
  const percent = share => `${Math.round((share ?? 0) * 100)} %`;
  memoryText.textContent = {
    learned: learned?.extended
      ? `Ergänzt: „${learned.title}“ – jetzt ${percent(learned.share)} gelernt`
      : (learned?.share ?? 1) < 0.85 ? `Teilweise gelernt: „${learned?.title}“ (${percent(learned.share)}) – den Rest beim nächsten Mal`
      : `Gelernt: „${learned?.title}“ – beim nächsten Mal erkennt VINYL den Song selbst`,
    local: memory?.state === 'partial' ? `Aus dem eigenen Gedächtnis – lernt den Rest (${percent(memory.share)} bekannt)`
      : 'Aus dem eigenen Gedächtnis',
    learning: 'Lernt diesen Song …',
    partial: `Teilweise gelernt (${percent(memory?.share)}) – lernt den Rest`,
    known: track?.provider === 'Titelliste' ? 'Gelernt – kam diesmal über die Titelliste, auch kostenlos'
      : 'Gelernt – diesmal noch online erkannt',
  }[state];
  memoryBadge.title = `${memory?.songs ?? 0} Songs im Gedächtnis`;
}

// ── fullscreen: only the stage, title included ──────────────────────────────
const fullscreenButton = $('#fullscreen');
const nativeFullscreen = Boolean(document.fullscreenEnabled || document.webkitFullscreenEnabled);
const fullscreenElement = () => document.fullscreenElement || document.webkitFullscreenElement;
let idleTimer = 0;

function setFullscreenState(on) {
  stage.dataset.fullscreen = on;
  fullscreenButton.setAttribute('aria-pressed', String(on));
  fullscreenButton.setAttribute('aria-label', on ? 'Vollbild beenden' : 'Vollbild');
  fullscreenButton.title = on ? 'Vollbild beenden (Esc)' : 'Vollbild (F)';
  if (on) stage.focus({ preventScroll: true });
  wake();
}

// iPhone Safari (and some embedded browsers) refuse element fullscreen: fill the window instead
function togglePseudoFullscreen(on = !stage.classList.contains('pseudo-fullscreen')) {
  stage.classList.toggle('pseudo-fullscreen', on);
  setFullscreenState(on);
}

async function toggleFullscreen() {
  if (stage.classList.contains('pseudo-fullscreen')) return togglePseudoFullscreen(false);
  if (!nativeFullscreen) return togglePseudoFullscreen(true);
  if (fullscreenElement()) return (document.exitFullscreen || document.webkitExitFullscreen).call(document);
  try {
    await (stage.requestFullscreen || stage.webkitRequestFullscreen).call(stage);
  } catch {
    togglePseudoFullscreen(true);
  }
}

const onFullscreenChange = () => setFullscreenState(fullscreenElement() === stage);
document.addEventListener('fullscreenchange', onFullscreenChange);
document.addEventListener('webkitfullscreenchange', onFullscreenChange);
fullscreenButton.addEventListener('click', toggleFullscreen);

// hide controls and cursor after a few quiet seconds in fullscreen
function wake() {
  stage.dataset.idle = 'false';
  clearTimeout(idleTimer);
  if (stage.dataset.fullscreen === 'true') idleTimer = setTimeout(() => { stage.dataset.idle = 'true'; }, 3000);
}
['pointermove', 'pointerdown', 'keydown'].forEach(type => stage.addEventListener(type, wake));
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && stage.classList.contains('pseudo-fullscreen')) togglePseudoFullscreen(false);
});

// ── settings dialog (the stream and the deck keep running underneath) ───────
const settingsDialog = $('#settings-dialog');
let settingsUi = null;
let settingsTarget = 0;
/** Open the settings; with `target`, scroll to that setting once it is shown (after logging in). */
async function openSettings(target) {
  if (!settingsUi) {
    const { initSettings } = await import('./settings.js');
    settingsUi = initSettings({ isActive: () => settingsDialog.open });
  } else {
    settingsUi.refresh();
  }
  if (!settingsDialog.open) settingsDialog.showModal();
  if (!target) return;
  const run = ++settingsTarget;
  const find = () => {
    if (run !== settingsTarget || !settingsDialog.open) return;
    const node = settingsDialog.querySelector(target);
    if (!node || node.closest('[hidden]')) return setTimeout(find, 300);   // still logging in
    const spot = node.closest('.card') ?? node;
    spot.scrollIntoView({ behavior: 'smooth', block: 'center' });
    spot.classList.add('is-pointed');
    setTimeout(() => spot.classList.remove('is-pointed'), 2400);
  };
  find();
}
$('#open-settings').addEventListener('click', e => {
  e.preventDefault();
  openSettings();
});
const closeSettings = async () => {
  if (settingsUi?.isDirty() && !await ask('Ungespeicherte Änderungen verwerfen?',
    'Du hast Einstellungen geändert, aber noch nicht gespeichert.', { ok: 'Verwerfen', cancel: 'Weiter bearbeiten', danger: true })) return false;
  settingsUi?.discard();
  settingsDialog.close();
  return true;
};
$('#close-settings').addEventListener('click', closeSettings);
settingsDialog.addEventListener('cancel', e => {   // Escape key
  e.preventDefault();
  closeSettings();
});
settingsDialog.addEventListener('click', e => {    // click on the backdrop
  if (e.target === settingsDialog) closeSettings();
});

// ── song memory and help: dialogs over the dashboard ────────────────────────
for (const dialog of document.querySelectorAll('.memory-dialog, .help-dialog')) {
  dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
}
const memoryPanel = createMemoryPanel($('#memory-dialog'), {
  onNeedsLogin: () => openSettings(),
  onChange: () => collection.refresh(),
});
$('#open-memory').addEventListener('click', () => memoryPanel.open());

const helpDialog = $('#help-dialog');
const helpSteps = [...helpDialog.querySelectorAll('.help-step')];
const helpDots = [...helpDialog.querySelectorAll('.help-dots i')];
let helpStep = 0;
function showHelpStep(step) {
  helpStep = Math.max(0, Math.min(helpSteps.length - 1, step));
  helpSteps.forEach((node, i) => { node.hidden = i !== helpStep; });
  helpDots.forEach((dot, i) => dot.classList.toggle('on', i === helpStep));
  $('#help-back').hidden = helpStep === 0;
  $('#help-next').textContent = helpStep === helpSteps.length - 1 ? 'Los geht’s' : 'Weiter';
}
function openHelp() {
  showHelpStep(0);
  helpDialog.showModal();
}
$('#help-back').addEventListener('click', () => showHelpStep(helpStep - 1));
$('#help-next').addEventListener('click', () => {
  if (helpStep === helpSteps.length - 1) helpDialog.close();
  else showHelpStep(helpStep + 1);
});
helpDialog.querySelectorAll('[data-setting]').forEach(button => button.addEventListener('click', () => {
  helpDialog.close();
  openSettings(button.dataset.setting);
}));
$('#open-help').addEventListener('click', openHelp);
helpDialog.addEventListener('close', () => {
  try { localStorage.setItem('vinyl-welcome', '1'); } catch { /* private mode */ }
});
// first visit on this device: a short tour of what to set up
let welcomed = true;
try { welcomed = Boolean(localStorage.getItem('vinyl-welcome')); } catch { /* private mode: don't nag */ }
if (!welcomed) setTimeout(() => { if (!document.querySelector('dialog[open]')) openHelp(); }, 1200);

// ── clock ────────────────────────────────────────────────────────────────────
const clock = $('#clock');
const tickClock = () => {
  clock.textContent = new Date().toLocaleString('de-AT', { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
};
tickClock();
setInterval(tickClock, 10000);

// ── 3D turntable (loaded last; the dashboard works without WebGL) ────────────
const tourButton = $('#tour');
import('./turntable/index.js')
  .then(({ createTurntable }) => {
    turntable = createTurntable(stage, {
      stationName: 'VINYL',
      onToggle: () => player.toggle(),
      onTourChange: touring => {
        stage.dataset.tour = touring;
        tourButton.setAttribute('aria-pressed', String(touring));
        tourButton.textContent = touring ? 'Fahrt beenden' : 'Kamerafahrt';
        if (touring) stage.focus({ preventScroll: true });   // so Escape ends it
      },
    });
    tourButton.addEventListener('click', () => turntable.toggleTour());
    stage.addEventListener('keydown', e => {
      if (e.key === 'f' || e.key === 'F') toggleFullscreen();
    });
    if (label.subtitle || label.image) turntable.setLabel(label);
    syncTurntable();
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
