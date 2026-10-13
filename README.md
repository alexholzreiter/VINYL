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
- **Camera tour** ("Kamerafahrt"): a music-video style flight through seven
  shots — stylus macro, grazing pass over the grooves, top-down on the spinning
  label, along the tonearm, the strobe — with widescreen bars and the current
  song as caption.
- **Live player** that proxies the Icecast stream through the dashboard, so
  only one port needs to be reachable.
- **Analog VU meters** with a true VU scale and needle ballistics
  (0 VU = −18 dBFS).
- **Status** for Icecast, DarkIce, listeners, bitrate, CPU temperature, memory
  and uptime.
- **Track recognition** (optional): identifies the record that is playing via
  AudD, ACRCloud or AcoustID, with automatic fallback, and puts the cover on
  the 3D record label.
- **Knows when a side ends** by listening for the run-out groove, and when the
  turntable pauses; the 3D deck mirrors the real one.
- **Settings page** with admin password for API keys and calibration.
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
| `VINYL_SILENCE_DB` | `-48` | Silence threshold; also adjustable in the settings page |
| `VINYL_SETTINGS_FILE` | `data/settings.json` | Where the settings page stores its values |
| `VINYL_RECOGNITION` | – | `demo` for a fake recogniser during development |

API keys can also be given as `VINYL_AUDD_TOKEN`, `VINYL_ACRCLOUD_HOST`,
`VINYL_ACRCLOUD_KEY`, `VINYL_ACRCLOUD_SECRET` and `VINYL_ACOUSTID_KEY`; the
settings page is the easier way.

## Settings page

Open the gear icon in the dashboard (`/settings`). On first visit you set an
admin password; after that the page asks for it. There you can

- enter API keys for the recognition services, switch them on and off and set
  the order in which they are asked,
- calibrate the silence threshold against a live level meter,
- enable a chime and system notifications for the end of a side (per device),
- set the station name.

Settings are stored in `data/settings.json` (mode 600) and apply immediately.
Saved keys are never sent back to the browser, only a masked hint. Environment
variables still work as defaults. Forgot the password?
`.venv/bin/python settings.py reset-password` on the Pi.

## Pauses, side end and track recognition

A background thread decodes the stream with `ffmpeg` (`sudo apt install ffmpeg`)
and follows what the turntable is doing. This happens locally on the Pi:

- **Music / pause:** silence between songs is ignored; after 10 s of silence
  the turntable counts as paused and the 3D arm returns.
- **End of side:** in the locked run-out groove the stylus clicks once per
  revolution (every 1.8 s at 33⅓, 1.33 s at 45 rpm). VINYL listens for that
  rhythm, shows a banner, optionally chimes, and the 3D arm rides the run-out.
- **Track recognition:** only while music plays, shortly after a new song
  starts, a snippet goes to the first ready service. No match, no quota or a
  bad key moves on to the next service; failing services pause themselves
  (10 minutes, or 6 hours for key/quota errors). If the service reports the
  song length, the next lookup waits for the end of the song.

| Service | What you need | Notes |
|---|---|---|
| [AudD](https://audd.io) | API token | 300 free requests, then paid. Matches from anywhere in a song |
| [ACRCloud](https://www.acrcloud.com) | host, access key, secret | Free trial. Create an "Audio & Video Recognition" project |
| [AcoustID](https://acoustid.org) | application key, plus `sudo apt install libchromaprint-tools` | Free and open, **experimental** here: it is built for whole files and only compares songs of similar length, so VINYL tries several typical lengths |

Shazam has no public API. Cover art comes from the service or from
MusicBrainz / the Cover Art Archive. `VINYL_RECOGNITION=demo` returns a fixed
fake track for UI work.

**Privacy:** nothing leaves your network unless a service is configured, and
then only short snippets while music is playing. Rare pressings, bootlegs and
records played at the wrong speed may not be recognised.

**System notifications** need HTTPS; over plain `http://` in the home network
browsers block them. The banner and the chime work everywhere.

## Development

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
VINYL_DEMO_AUDIO=~/Music/test.mp3 .venv/bin/python app.py
```

There is no build step. The frontend is plain ES modules:

```
app.py                          Flask app: status API, stream proxy, cover endpoint
recognition.py                  stream listener: pauses, run-out, recognition services
settings.py                     settings file and admin password
static/js/main.js               wires the dashboard together
static/js/settings.js           settings page
static/js/dashboard/            player, VU meters, status polling
static/js/turntable/            the 3D deck
  ├─ index.js                   scene setup and the turntable's mechanics
  ├─ parts.js                   geometry (plinth, platter, record, tonearm …)
  ├─ textures.js                procedural textures and the record label
  ├─ studio.js                  renderer, environment lighting, shadows
  ├─ orbit.js                   camera controls
static/vendor/three/            pinned three.js build
```

In the browser console, `document.querySelector('#stage').vinyl` exposes the
scene, camera and mechanical state for debugging.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

[MIT](LICENSE). Third-party components are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
