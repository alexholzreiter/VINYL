// Side-end alerts: an in-page banner always, plus an optional gong and system notification.
// Preferences are per device (localStorage), since they're about this browser.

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

/** Two soft sine tones, like a hi-fi chime. Generated, so no audio file is needed. */
function gong() {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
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
  setTimeout(() => ctx.close(), 2500);
}

export function announceSideEnd(lastTrack) {
  const prefs = loadNotifyPrefs();
  if (prefs.sound) {
    try { gong(); } catch { /* audio blocked until the user interacts with the page */ }
  }
  if (prefs.system && systemNotificationsAvailable() && Notification.permission === 'granted') {
    new Notification('Seite zu Ende', {
      body: lastTrack ? `Zuletzt: ${lastTrack.artist} – ${lastTrack.title}. Zeit zum Umdrehen.` : 'Zeit zum Umdrehen.',
      tag: 'vinyl-side-end',
    });
  }
}
