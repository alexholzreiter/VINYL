// Live stream player. Analysis is tapped before the volume stage, so the VU
// meters show the stream level, not how loud the listener has turned it.

export function createPlayer(audio, { onState } = {}) {
  let context, gain, analysers, buffers;
  const listeners = new Set();

  function setupGraph() {
    context = new (window.AudioContext || window.webkitAudioContext)();
    const source = context.createMediaElementSource(audio);
    const splitter = context.createChannelSplitter(2);
    analysers = [0, 1].map(ch => {
      const a = context.createAnalyser();
      a.fftSize = 2048;
      splitter.connect(a, ch);
      return a;
    });
    buffers = analysers.map(a => new Float32Array(a.fftSize));
    gain = context.createGain();
    gain.gain.value = volume;
    source.connect(splitter);
    source.connect(gain).connect(context.destination);
  }

  let volume = 0.7;
  const emit = (state, detail) => { onState?.(state, detail); listeners.forEach(fn => fn(state, detail)); };

  // The listener wants to hear the stream. Drops (Pi restarted, Wi-Fi hiccup) are
  // repaired automatically until they press pause.
  let wanted = false, retryTimer = 0, stallTimer = 0, showTimer = 0, retries = 0, lastTime = 0, stuckSince = 0;

  async function connect() {
    // A live stream should start at "now", not where a stale buffer left off.
    audio.src = `audio?t=${Date.now()}`;
    emit('loading');
    await context.resume();
    await audio.play();
  }

  function reconnectSoon(reason) {
    if (!wanted || retryTimer) return;
    const delay = Math.min(30000, 1500 * 2 ** retries++);
    emit('loading', reason);
    retryTimer = setTimeout(async () => {
      retryTimer = 0;
      try { await connect(); } catch { reconnectSoon(reason); }
    }, delay);
  }

  async function play() {
    wanted = true;
    retries = 0;
    try {
      if (!context) setupGraph();
      await connect();
    } catch (err) {
      reconnectSoon(err.message);
    }
  }

  function pause() {
    wanted = false;
    clearTimeout(retryTimer); clearTimeout(stallTimer);
    retryTimer = stallTimer = 0;
    audio.pause();
    // Drop the connection so the Pi doesn't keep streaming to a paused tab.
    audio.removeAttribute('src');
    audio.load();
    // load() aborts the element, which swallows the queued 'pause' event
    emit('paused');
  }

  audio.addEventListener('playing', () => {
    retries = 0;
    clearTimeout(stallTimer); clearTimeout(showTimer);
    stallTimer = showTimer = 0;
    emit('playing');
  });
  const stalled = () => {
    // short buffer hiccups are normal on a live stream; only say so if it lasts
    clearTimeout(showTimer);
    showTimer = setTimeout(() => emit('loading'), 1500);
    clearTimeout(stallTimer);
    // buffering for more than a few seconds on a live stream means the connection is gone
    stallTimer = setTimeout(() => reconnectSoon('Verbindung wird wiederhergestellt'), 8000);
  };
  audio.addEventListener('waiting', stalled);
  audio.addEventListener('stalled', stalled);
  audio.addEventListener('pause', () => { if (!wanted) emit('paused'); });
  audio.addEventListener('ended', () => reconnectSoon('Stream beendet – verbinde neu'));
  audio.addEventListener('error', () => { if (wanted) reconnectSoon('Stream nicht erreichbar – verbinde neu'); });
  // last resort: the clock stops moving although we should be playing
  setInterval(() => {
    if (!wanted || retryTimer || audio.paused) return;
    if (audio.currentTime !== lastTime) { lastTime = audio.currentTime; stuckSince = 0; return; }
    stuckSince ||= Date.now();
    if (Date.now() - stuckSince > 12000) { stuckSince = 0; reconnectSoon('Verbindung wird wiederhergestellt'); }
  }, 3000);

  return {
    /** true while the listener wants playback, also during an automatic reconnect */
    get playing() { return wanted; },
    toggle() { return wanted ? pause() : play(); },
    play, pause,
    setVolume(v) { volume = v; if (gain) gain.gain.setTargetAtTime(v, context.currentTime, 0.02); },
    /** [left, right] as { rms, peak }, or null when nothing is playing. */
    levels() {
      if (!analysers || audio.paused || !wanted) return null;
      return analysers.map((a, i) => {
        const data = buffers[i];
        a.getFloatTimeDomainData(data);
        let sum = 0, peak = 0;
        for (const x of data) { sum += x * x; peak = Math.max(peak, Math.abs(x)); }
        return { rms: Math.sqrt(sum / data.length), peak };
      });
    },
  };
}
