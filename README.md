# VINYL

A web dashboard for streaming a real turntable from a Raspberry Pi — with an
interactive 3D record player that plays along.

```
Turntable → USB audio interface → DarkIce → Icecast2 → VINYL (Flask) → your browser
```

- **3D turntable** built entirely in code with three.js. Procedural vinyl
  with track bands and an anisotropic groove sheen, a cueing tonearm that
  lifts, swings in and lowers, direct-drive spin-up, a working strobe and
  image-based studio lighting. No image or model files.
- **Live player** that proxies the Icecast stream through the dashboard, so
  only one port needs to be reachable.
- **Analog VU meters** with a true VU scale and needle ballistics
  (0 VU = −18 dBFS).
- **Status** for Icecast, DarkIce, listeners, bitrate, CPU temperature, memory
  and uptime.
- Works offline on your LAN: no CDNs, no external fonts.

The interface is in German.

## Requirements

- Python 3.10+
- A working Icecast2 mountpoint, usually fed by DarkIce on a Raspberry Pi.
  The dashboard reads `systemctl` to show whether `icecast2` and `darkice` are
  running; on other systems those two show as offline.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
VINYL_ICECAST_URL=http://127.0.0.1:8000 VINYL_MOUNT=/rapi.mp3 .venv/bin/python app.py
```

Then open `http://<pi-address>:8080`.

### Configuration

All settings are environment variables (see [`.env.example`](.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `VINYL_ICECAST_URL` | `http://127.0.0.1:8000` | Icecast base URL |
| `VINYL_MOUNT` | `/rapi.mp3` | Mountpoint to play and report on |
| `VINYL_STATION` | `VINYL Radio` | Fallback station name (Icecast's `server_name` wins) |
| `VINYL_HOST` / `VINYL_PORT` | `0.0.0.0` / `8080` | Listen address |
| `VINYL_DEMO_AUDIO` | – | Path to an MP3 that is looped as a fake live stream, for development without a Pi |

## Development

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
VINYL_DEMO_AUDIO=~/Music/test.mp3 .venv/bin/python app.py
```

There is no build step. The frontend is plain ES modules:

```
static/js/main.js               wires the page together
static/js/dashboard/            player, VU meters, status polling
static/js/turntable/            the 3D deck
  ├─ index.js                   scene setup and the turntable's mechanics
  ├─ parts.js                   geometry (plinth, platter, record, tonearm …)
  ├─ textures.js                procedural textures and the record label
  ├─ studio.js                  renderer, environment lighting, shadows
  └─ orbit.js                   camera controls
static/vendor/three/            pinned three.js build
```

In the browser console, `document.querySelector('#stage').vinyl` exposes the
scene, camera and mechanical state for debugging.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md). The next big feature is identifying
the record that is playing via audio fingerprinting.

## License

[MIT](LICENSE). Third-party components are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
