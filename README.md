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
- **Track recognition** (optional): identifies the record that is playing via
  audio fingerprinting and puts its cover on the 3D record label.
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
| `VINYL_SILENCE_DB` | `-48` | Level that counts as the gap between songs; set a few dB above your noise floor |
| `VINYL_RECOGNITION` | auto | `audd`, `acrcloud`, `demo` or `off`; picked automatically when a key is set |

## Track recognition

VINYL can tell you what is on the platter. A background thread decodes the
stream with `ffmpeg`, watches for the short silences between songs and, about
12 seconds into each new song, sends a snippet to a fingerprinting service.
When the service reports the song length, the next lookup is scheduled for the
end of the song, so a whole LP side needs only a few requests. Cover art comes
from the provider or from MusicBrainz / the Cover Art Archive.

1. Install ffmpeg: `sudo apt install ffmpeg`
2. Get an API key from one provider and set it:

| Provider | Variables | Notes |
|---|---|---|
| [AudD](https://audd.io) | `VINYL_AUDD_TOKEN` | Simplest setup; matches from anywhere in a song |
| [ACRCloud](https://www.acrcloud.com) | `VINYL_ACRCLOUD_HOST`, `VINYL_ACRCLOUD_KEY`, `VINYL_ACRCLOUD_SECRET` | Create an "Audio & Video Recognition" project |

Both have free tiers; check their current pricing and terms.
`VINYL_RECOGNITION=demo` returns a fixed fake track for UI work.

**Privacy:** without a configured provider, no audio leaves your network. With
one, only short snippets are sent, and only while music is playing. Rare
pressings, bootlegs and records played at the wrong speed may not be
recognised; the dashboard then simply keeps the default label.

## Development

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
VINYL_DEMO_AUDIO=~/Music/test.mp3 .venv/bin/python app.py
```

There is no build step. The frontend is plain ES modules:

```
app.py                          Flask app: status API, stream proxy, cover endpoint
recognition.py                  stream listener, gap detection, providers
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

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

[MIT](LICENSE). Third-party components are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
