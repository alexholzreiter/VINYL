// Polls /api/status and fills every element marked with data-field="…".

const fields = () => document.querySelectorAll('[data-field]');

function format(key, s) {
  switch (key) {
    case 'icecast':
    case 'darkice': return s[key] ? 'Online' : 'Offline';
    case 'bitrate': return s.bitrate ? `${s.bitrate} kbps` : '—';
    case 'temp': return s.temp == null ? '—' : `${s.temp.toFixed(1)} °C`;
    case 'ram': return s.ram == null ? '—' : `${s.ram} %`;
    case 'host': return location.hostname;
    default: return s[key] ?? '—';
  }
}

export function startStatusPolling({ onUpdate, interval = 5000 } = {}) {
  let delay = interval;
  async function tick() {
    try {
      const r = await fetch('api/status', { cache: 'no-store' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const s = await r.json();
      for (const node of fields()) {
        const key = node.dataset.field;
        node.textContent = format(key, s);
        if (key === 'icecast' || key === 'darkice') node.dataset.ok = s[key];
      }
      const bar = document.querySelector('[data-bar="ram"]');
      if (bar) bar.style.setProperty('--value', `${s.ram ?? 0}%`);
      onUpdate?.(s);
      delay = interval;
    } catch (err) {
      onUpdate?.(null, err);
      delay = Math.min(delay * 2, 60000);   // back off while the Pi is unreachable
    }
    setTimeout(tick, delay);
  }
  tick();
}
