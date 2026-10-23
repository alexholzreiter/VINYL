import { createPlayer } from './dashboard/player.js';
import { createVuMeter } from './dashboard/vu.js';
import { startStatusPolling } from './dashboard/status.js';
import { announceSideEnd } from './dashboard/notify.js';
import { createCollection } from './dashboard/collection.js';
import { createMemoryPanel } from './dashboard/memory.js';
import { ask, tell } from './dashboard/dialogs.js';
import { t, locale } from './i18n.js';

const $ = sel => document.querySelector(sel);

// ── player ───────────────────────────────────────────────────────────────────
const playButton = $('#play');
const playerStatus = $('#player-status');
let turntable = null;
const stage = $('#stage');
let source = 'starting';   // what the real turntable does, as heard by the Pi
let flipped = false;       // "Record turned over" clicked; the Pi may still hear the run-out for a moment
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

const messages = { loading: t('Connecting …'), playing: t('Live, connected'), paused: t('Ready'), error: t('Error') };
const player = createPlayer($('#audio'), {
  onState(state, detail) {
    document.body.dataset.player = state;
    playButton.setAttribute('aria-pressed', String(state === 'playing' || state === 'loading'));
    playButton.setAttribute('aria-label', state === 'playing' ? t('Pause the stream') : t('Play the stream'));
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

/** Recognition sources as shown: the server's internal names, translated. */
const providerName = name => ({ 'Gedächtnis': t('memory'), 'Titelliste': t('track list') })[name] ?? name;

// ── status & now playing ─────────────────────────────────────────────────────
const badge = $('#on-air');
const recognitionChip = $('#recognition');
const memoryBadge = $('#memory'), memoryText = $('#memory-text');
let lastLearned = null, learnedUntil = 0;
const coverWrap = $('#np-cover-wrap'), coverImg = $('#np-cover');
const label = { subtitle: null, image: null };
let coverUrl = null;

const idleText = {
  paused: t('Recognition paused – turntable stopped'),
  side_end: t('Recognition paused – side ended'),
  offline: t('Recognition waits for the stream'),
  starting: t('Recognition starting …'),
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
    badge.lastChild.textContent = s ? (live ? 'On Air' : 'Offline') : t('No connection');

    const r = s?.recognition, track = r?.track;
    const playing = (s?.turntable?.source ?? 'music') === 'music';
    // the last recognised song is no longer the one playing: a new song started or it must have ended
    const newSong = Boolean(track && !track.current && playing);
    const describe = t => [t.artist, t.album, t.year].filter(Boolean).join(' · ');
    if (newSong) {
      $('#now-title').textContent = r.state === 'identifying' ? t('Recognising the song …') : t('New song');
      $('#now-meta').textContent = t('Last recognised: {title} · {artist}', { title: track.title, artist: track.artist });
    } else {
      $('#now-title').textContent = track?.title || s?.title || (live ? t('Live from the turntable') : t('Nothing playing right now'));
      $('#now-meta').textContent = track ? (track.current ? describe(track) : t('Last played · {details}', { details: describe(track) })) : '';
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
    $('#caption-title').textContent = (newSong ? track.album : track?.title) ?? (live ? t('Live from the turntable') : '');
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
          ? t('The stylus is circling in the run-out groove ({rpm}).', { rpm: runoutRpm === 45 ? '45' : '33⅓' })
          : t('The tonearm has returned at the end of the side.');
        $('#side-end-text').textContent = track
          ? t('Last song: “{title}” by {artist}. {how}', { title: track.title, artist: track.artist, how })
          : t('{how} Time to turn the record over.', { how });
        sideEndBanner.hidden = false;
        if (previous !== 'starting') announceSideEnd(track);
      } else {
        sideEndBanner.hidden = true;
      }
    }
    document.title = source === 'side_end' && !flipped ? `● ${t('Side ended')} · VINYL` : `VINYL · ${s?.station ?? ''}`;

    const state = r && r.state !== 'off' ? (r.error ? 'error' : r.state) : null;
    recognitionChip.hidden = !state;
    if (state) {
      recognitionChip.dataset.state = state === 'idle' ? 'paused' : state;
      recognitionChip.textContent =
        state === 'error' ? t('Song recognition: {error}', { error: t(r.error) })
        : state === 'identifying' ? t('Recognising …')
        : state === 'idle' ? idleText[flipped ? 'paused' : source] ?? t('Recognition paused')
        : newSong ? t('New song – not recognised yet')
        : track?.current ? (track.provider === 'Gedächtnis' ? t('Recognised without an online service – free')
                                                            : t('Recognised by {service}', { service: providerName(track.provider) }))
        : t('Recognition is listening');
    }
    showMemory(r?.memory, track, newSong);
    // "Wrong song?" for the song that is playing now
    rejectButton.hidden = !(track?.current && !newSong && playing && track.provider !== 'Demo');
    rejectButton.dataset.recognizedAt = track?.recognized_at ?? '';
    rejectButton.dataset.title = track ? `${track.title} – ${track.artist}` : '';

    if (s && s.station !== label.subtitle) {
      label.subtitle = s.station;
      turntable?.setLabel(label);
    }
  },
});

// ── "Wrong song?": forget the recognition, don't learn it, ask again ──────
const rejectButton = $('#reject-song');
rejectButton.addEventListener('click', async () => {
  const at = Number(rejectButton.dataset.recognizedAt);
  if (!await ask(t('Wrong song?'), t('VINYL forgets “{song}”, does not learn it and recognises the song again – without the service that got it wrong.', { song: rejectButton.dataset.title }),
                 { ok: t('Recognise again') })) return;
  const r = await fetch('api/recognition/reject', { method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Vinyl': '1' }, body: JSON.stringify({ recognized_at: at }) });
  rejectButton.hidden = true;
  if (!r.ok && r.status !== 409) tell(t('That did not work'), t('The Pi answered with error {status}.', { status: r.status }));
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
      ? t('Completed: “{title}” – now {percent} learned', { title: learned.title, percent: percent(learned.share) })
      : (learned?.share ?? 1) < 0.85 ? t('Partly learned: “{title}” ({percent}) – the rest next time', { title: learned?.title, percent: percent(learned.share) })
      : t('Learned: “{title}” – next time VINYL recognises it by itself', { title: learned?.title }),
    local: memory?.state === 'partial' ? t('From its own memory – learning the rest ({percent} known)', { percent: percent(memory.share) })
      : t('From its own memory'),
    learning: t('Learning this song …'),
    partial: t('Partly learned ({percent}) – learning the rest', { percent: percent(memory?.share) }),
    known: track?.provider === 'Titelliste' ? t('Learned – came from the track list this time, also free')
      : t('Learned – recognised online this time'),
  }[state];
  memoryBadge.title = t('{n} songs in memory', { n: memory?.songs ?? 0 });
}

// ── fullscreen: only the stage, title included ──────────────────────────────
const fullscreenButton = $('#fullscreen');
const nativeFullscreen = Boolean(document.fullscreenEnabled || document.webkitFullscreenEnabled);
const fullscreenElement = () => document.fullscreenElement || document.webkitFullscreenElement;
let idleTimer = 0;

function setFullscreenState(on) {
  stage.dataset.fullscreen = on;
  fullscreenButton.setAttribute('aria-pressed', String(on));
  fullscreenButton.setAttribute('aria-label', on ? t('Leave full screen') : t('Full screen'));
  fullscreenButton.title = on ? t('Leave full screen (Esc)') : t('Full screen (F)');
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
  if (settingsUi?.isDirty() && !await ask(t('Discard unsaved changes?'),
    t('You changed settings but have not saved them yet.'), { ok: t('Discard'), cancel: t('Keep editing'), danger: true })) return false;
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
  $('#help-next').textContent = helpStep === helpSteps.length - 1 ? t('Let’s go') : t('Next');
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
// VINYL Deck badge: on a computer a QR code to scan with the iPhone; on a phone or tablet straight to the store
const appStoreDialog = $('#appstore-dialog');
appStoreDialog.addEventListener('click', e => { if (e.target === appStoreDialog) appStoreDialog.close(); });
document.addEventListener('click', e => {
  if (!e.target.closest('[data-appstore]') || matchMedia('(pointer: coarse)').matches) return;
  e.preventDefault();
  appStoreDialog.showModal();
});
// first visit on this device: a short tour of what to set up
let welcomed = true;
try { welcomed = Boolean(localStorage.getItem('vinyl-welcome')); } catch { /* private mode: don't nag */ }
if (!welcomed) setTimeout(() => { if (!document.querySelector('dialog[open]')) openHelp(); }, 1200);

// ── clock ────────────────────────────────────────────────────────────────────
const clock = $('#clock');
const tickClock = () => {
  clock.textContent = new Date().toLocaleString(locale, { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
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
        tourButton.textContent = touring ? t('End tour') : t('Camera tour');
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
    $('#stage-message').textContent = t('3D view not available – the stream still works.');
  });
