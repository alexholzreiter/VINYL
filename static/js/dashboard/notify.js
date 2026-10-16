// Side-end alerts: an in-page banner always, plus an optional gong and system notification.
// Preferences are per device (localStorage), since they're about this browser.
import { t } from '../i18n.js';

const KEY = 'vinyl.notify';

export function loadNotifyPrefs() {
  try {
    return { sound: false, system: false, ...JSON.parse(localStorage.getItem(KEY) || '{}') };
  } catch {
    return { sound: false, system: false };
  }
}

export function saveNotifyPrefs(prefs) {
  try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* private mode */ }
}

export const systemNotificationsAvailable = () => 'Notification' in window && window.isSecureContext;

// Browsers keep audio muted unless it starts from a click or tap. A chime that plays
// minutes later, on its own, therefore needs an audio context that was unlocked by
// an earlier interaction (pressing Play, opening the settings, anything).
let audio = null;
function unlock() {
  try {
    audio ??= new (window.AudioContext || window.webkitAudioContext)();
    if (audio.state === 'suspended') audio.resume();
  } catch { /* no Web Audio */ }
}
['pointerdown', 'keydown', 'touchend'].forEach(type => window.addEventListener(type, unlock, { capture: true, passive: true }));

/** Two soft sine tones, like a hi-fi chime. Generated, so no audio file is needed. */
export async function gong() {
  unlock();
  if (!audio) return false;
  if (audio.state !== 'running') {
    try { await audio.resume(); } catch { /* still locked */ }
  }
  if (audio.state !== 'running') return false;
  const ctx = audio;
  [[659.3, 0], [523.3, 0.35]].forEach(([freq, at]) => {
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0, ctx.currentTime + at);
    gain.gain.linearRampToValueAtTime(0.25, ctx.currentTime + at + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + at + 1.6);
    osc.connect(gain).connect(ctx.destination);
    osc.start(ctx.currentTime + at);
    osc.stop(ctx.currentTime + at + 1.7);
  });
  return true;
}

export function announceSideEnd(lastTrack) {
  const prefs = loadNotifyPrefs();
  if (prefs.sound) gong();
  if (prefs.system && systemNotificationsAvailable() && Notification.permission === 'granted') {
    new Notification(t('Side ended'), {
      body: lastTrack ? t('Last: {artist} – {title}. Time to turn the record over.', { artist: lastTrack.artist, title: lastTrack.title })
                      : t('Time to turn the record over.'),
      tag: 'vinyl-side-end',
    });
  }
}
