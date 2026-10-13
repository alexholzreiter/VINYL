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

  async function play() {
    try {
      if (!context) setupGraph();
      // A live stream should start at "now", not where a stale buffer left off.
      audio.src = `audio?t=${Date.now()}`;
      emit('loading');
      await context.resume();
      await audio.play();
    } catch (err) {
      emit('error', err.message);
    }
  }

  function pause() {
    audio.pause();
    // Drop the connection so the Pi doesn't keep streaming to a paused tab.
    audio.removeAttribute('src');
    audio.load();
    // load() aborts the element, which swallows the queued 'pause' event
    emit('paused');
  }

  audio.addEventListener('playing', () => emit('playing'));
  audio.addEventListener('waiting', () => emit('loading'));
  audio.addEventListener('pause', () => emit('paused'));
  audio.addEventListener('error', () => { if (audio.getAttribute('src')) emit('error', 'Stream nicht erreichbar'); });

  return {
    get playing() { return !audio.paused; },
    toggle() { return audio.paused ? play() : pause(); },
    play, pause,
    setVolume(v) { volume = v; if (gain) gain.gain.setTargetAtTime(v, context.currentTime, 0.02); },
    /** [left, right] as { rms, peak }, or null when nothing is playing. */
    levels() {
      if (!analysers || audio.paused) return null;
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
