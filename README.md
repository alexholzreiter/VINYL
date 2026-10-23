<div align="center">

# V I N Y L

**Your record player, live on every screen in the house.**

Stream a real turntable from a Raspberry Pi — with a hand-built 3D record player
that plays along, true VU meters, track recognition and a camera that knows
how to film a spinning record.

[![License: MIT](https://img.shields.io/badge/license-MIT-d8b27a?style=flat-square)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3b2a1c?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![three.js](https://img.shields.io/badge/three.js-r168-1b1b1f?style=flat-square&logo=threedotjs&logoColor=white)](https://threejs.org)
[![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-3%20and%20newer-c51a4a?style=flat-square&logo=raspberrypi&logoColor=white)](#install-on-the-raspberry-pi)
[![No build step](https://img.shields.io/badge/build%20step-none-6a8f73?style=flat-square)](#development)

<a href="https://apps.apple.com/app/id6824310306"><img src="docs/site/appstore-badge-en.svg" alt="Download VINYL Deck for Apple TV on the App Store" height="44"></a>

[vinyl.klickwerk.digital](https://vinyl.klickwerk.digital) · [VINYL Deck for Apple TV](#on-the-tv-vinyl-deck)

<img src="docs/images/dashboard.jpg" alt="VINYL dashboard: 3D turntable playing a record, now-playing card with cover art, analog VU meters and stream status" width="100%">

</div>

---

## Why

A turntable in the living room, a Raspberry Pi next to it, and the music
playing on the phone in the kitchen. **VINYL** is the dashboard for exactly
that: it plays the live stream in any browser, shows what's on the platter and
looks the part — a dark studio aesthetic around a 3D turntable that mirrors
what the real one is doing.

## Highlights

|  |  |
|---|---|
| 🎛️ **3D turntable, built in code** | Plinth, platter, tonearm and record are modelled from scratch in three.js — no model or image files. Procedural vinyl with real track bands and the anisotropic groove sheen that makes records look like records. The arm lifts, swings in and lowers; the platter spins up like a direct drive; the 33⅓ strobe dots stand still at the right speed. |
| 🎬 **Camera tour** | One click and the camera films your record like a music video: seven shots from the stylus in the groove to the spinning label, widescreen bars and the current song as caption. Works in fullscreen, too. |
| 🔎 **Knows what's playing** | Track recognition via AudD, ACRCloud or AcoustID with automatic fallback. The cover lands on the "Now playing" card and on the label of the 3D record. |
| 💿 **Knows when the side ends** | Listens for the once-per-revolution click of the run-out groove — or, for turntables with auto-return, notices the arm lifting after a played side. A banner (and an optional chime) tells you it's time to flip; click **"Platte gewendet"** and the 3D record turns over, label B up, and the arm drops into the lead-in. |
| 📚 **Your record collection** | Every recognised record lands in a coverflow with play counts, when you last played it and your favourite song. Stored on the Pi; misidentified records can be removed. |
| 📈 **Real VU meters** | A true VU scale with needle ballistics modelled after the real movement (0 VU = −18 dBFS), plus a peak LED. |
| ⚙️ **Settings in the browser** | API keys, service order and silence calibration behind an admin password — saved instantly, without interrupting the music. |
| 🏠 **Runs on your LAN** | No CDN, no external fonts, no cloud account needed. Only the optional recognition services talk to the internet. |

## The camera tour

<table>
  <tr>
    <td width="50%"><img src="docs/images/tour-grooves.jpg" alt="Low camera gliding over the grooves of the spinning record"></td>
    <td width="50%"><img src="docs/images/tour-tonearm.jpg" alt="Profile view along the tonearm over the record"></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/tour-label.jpg" alt="Top-down view of the spinning label showing the recognised album cover"></td>
    <td width="50%"><img src="docs/images/tour-overview.jpg" alt="Wide establishing shot of the turntable"></td>
  </tr>
</table>

Drag, press <kbd>Esc</kbd> or hit "Nahansicht" to take the camera back.
<kbd>F</kbd> toggles fullscreen.

## Your record collection

<img src="docs/images/collection.jpg" alt="Coverflow of played records with play counts, favourite song and top tracks, next to the status card" width="100%">

Browse with the arrows, the keyboard, a sideways swipe or by clicking a sleeve.
The record on the platter is marked "playing now" and moves to the centre.
Remasters, deluxe editions and co-artist credits count as the same record.
"Bearbeiten" merges two records or moves single songs to another record;
misidentified records can be removed.

## Settings and phone

<table>
  <tr>
    <td width="68%"><img src="docs/images/settings.jpg" alt="Settings dialog with recognition services, silence calibration and notifications"></td>
    <td width="32%"><img src="docs/images/mobile.jpg" alt="VINYL on a phone"></td>
  </tr>
</table>

## On the TV: VINYL Deck

<img src="docs/site/appletv-en-1.jpg" alt="VINYL Deck on Apple TV: the 3D turntable with VU meters and the song that is playing" width="100%">

**VINYL Deck** brings VINYL to the Apple TV. It finds your VINYL on the network by
itself (Bonjour, no IP address), plays the music through the TV or AirPlay speakers
and shows the 3D turntable with VU meters and every song as a music-video caption.
"Wrong song?" works right from the remote, and a demo with a real song lets you try
it without a turntable.

- Apple TV with tvOS 26 or later – Apple TV 4K shows the full 3D turntable, Apple TV HD a simplified view
- needs this VINYL server in the same network
- one-time purchase, no subscription, no tracking – it supports this free, open-source project

<a href="https://apps.apple.com/app/id6824310306"><img src="docs/site/appstore-badge-en.svg" alt="Download VINYL Deck on the App Store" height="44"></a>

## Languages

The dashboard speaks English and German. It follows the browser's language; under
*Settings → General → Language* each browser can pick one for good. Translations live in
`translations/<language>.json`, with the English text as the key – adding a language is
one JSON file (`tests/test_i18n.py` checks that every text has a translation).

## How it works

```
Turntable ─▶ USB audio interface ─▶ DarkIce ─▶ Icecast2 ─┬─▶ VINYL (Flask) ─▶ browsers in your network
                                                         │      │
                                                         │      ├─ /audio        stream proxy, one port for everything
                                                         │      ├─ /api/status   Icecast, services, Pi health
                                                         └──────┴─ listener      ffmpeg → pauses, run-out, recognition
```

The listener decodes the stream locally and follows the turntable: **music**,
**paused** (25 s of silence) or **side end** (run-out click every 1.8 s at
33⅓ or 1.33 s at 45 rpm). Only while music plays, shortly after a new song
starts, does it send a short snippet to a recognition service — and if the
service reports the song length, the next lookup waits for the end of the song.

## Install on the Raspberry Pi

You need a turntable with a line output (or a phono preamp), a USB audio interface and a
Raspberry Pi 3, 4 or 5 with Raspberry Pi OS in your home network. Plug in the USB audio
interface, then run on the Pi:

```bash
curl -fsSL https://vinyl.klickwerk.digital/install.sh | bash
```

The installer shows what it will do and asks once. It installs DarkIce and Icecast from
the Raspberry Pi OS package sources, sets them up for your USB audio input (Icecast with
random passwords, reachable only on the Pi), installs the latest
[VINYL release](https://github.com/alexholzreiter/VINYL/releases) in `~/vinyl` and starts
everything as services. It takes about ten minutes. Then open `http://<pi-name>.local:8080`,
click the gear and set an admin password.

**Updating:** run the same command again. Settings, the record collection and the song
memory stay; an existing DarkIce or Icecast setup is never touched. Options:
`--version v1.0.0`, `--device plughw:CARD=CODEC,DEV=0`, `--dir ~/vinyl`, `--yes`
(see [`docs/install.sh`](docs/install.sh)).

<details>
<summary>Manual installation</summary>

Set up **DarkIce → Icecast2** yourself (VINYL only needs the Icecast mountpoint), then:

```bash
sudo apt install ffmpeg libopenblas0 libchromaprint-tools   # listener, song memory (numpy), optional AcoustID
git clone https://github.com/alexholzreiter/VINYL.git ~/vinyl
cd ~/vinyl
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                            # adjust Icecast URL and mountpoint
```

Run it as a service, so it starts with the Pi and restarts on failure:

```bash
sed "s/__USER__/$USER/g" deploy/vinyl.service | sudo tee /etc/systemd/system/vinyl.service
sudo systemctl daemon-reload && sudo systemctl enable --now vinyl
```

Open `http://<pi-address>:8080`, click the gear and set an admin password.

</details>

### Track recognition

Pick one or more services in the settings — VINYL asks them in your order and
moves on when one has no match, no quota left or a bad key.

| Service | What you need | Notes |
|---|---|---|
| [AudD](https://audd.io) | API token | 300 free requests, then pay-as-you-go. Matches from anywhere in a song |
| [ACRCloud](https://www.acrcloud.com) | host, access key, secret | Free trial. Create an "Audio & Video Recognition" project with the *ACRCloud Music* bucket; ticking *deezer* gives better covers |
| [AcoustID](https://acoustid.org) | application key | Free and open, **experimental** here: built for whole files, so VINYL tries several typical song lengths |

Covers come from the service, then Deezer, iTunes and MusicBrainz / Cover Art
Archive — whichever has one first. Shazam has no public API.

**Keeping costs down.** Two things make the paid services the exception:

- **Track list:** after one recognised song, VINYL fetches the record's track
  list from MusicBrainz (free, preferring the original vinyl pressing) and
  follows the side song by song. A service is asked again only after a pause,
  at a new side, or when a song's length doesn't match the list.
- **Song memory:** every song that is known for sure is fingerprinted and
  remembered on the Pi. The next time the record is played, VINYL recognises it
  by itself — free, offline, with the exact position in the song. The memory is
  always asked first; it costs about 3–4 % CPU on a Pi 3 and needs `numpy`
  (`VINYL_MEMORY=off` disables it).

A new record typically needs one or two paid requests per side; records you
have played before need none.

> **Privacy** — nothing leaves your network unless a service is configured,
> and then only ~12–30 s snippets while music is playing. Saved API keys are
> never sent back to the browser.

### Calibrating pauses and side ends

Lift the tonearm, open the settings and press **"Set to current noise + 6 dB"**. The live meter shows your noise floor; everything below the
threshold counts as silence.

A side end needs at least **2 minutes of unbroken silence** (3 or 5 minutes
selectable), so quiet passages never trigger it. If your turntable lifts the
arm by itself at the end of a side, switch on **"Auto-return"**: a long
silence after at least four minutes of music then counts as the end of the
side even without a run-out click.

### Input too quiet?

Peaks should land around −6…−3 dBFS. Many USB audio interfaces have no capture
gain control, so the best fix is more gain on the phono preamp. Otherwise ALSA
can add gain in software before DarkIce (it raises music and noise alike, so
it makes the stream louder, not cleaner). `/etc/asound.conf`:

```
pcm.vinyl_boost {
    type softvol
    slave.pcm "plughw:CARD=CODEC,DEV=0"     # your interface, see: arecord -l
    control { name "VINYL Boost Capture Volume"; card CODEC }
    min_dB -10.0
    max_dB 8.0
    resolution 181
}
```

Then set `device = vinyl_boost` in `/etc/darkice.cfg`, choose the gain and keep it:

```bash
sudo amixer -c CODEC cset name="VINYL Boost Capture Volume" 150   # 150 = +5 dB (0.1 dB per step from −10 dB)
sudo alsactl store && sudo systemctl restart darkice
```

Raise VINYL's silence threshold by the same amount in the settings.

## Configuration

Everything important is in the settings dialog. Environment variables (see
[`.env.example`](.env.example)) set the basics and act as defaults:

| Variable | Default | Meaning |
|---|---|---|
| `VINYL_ICECAST_URL` | `http://127.0.0.1:8000` | Icecast base URL |
| `VINYL_MOUNT` | `/rapi.mp3` | Mountpoint to play and report on |
| `VINYL_STATION` | `VINYL Radio` | Fallback station name |
| `VINYL_HOST` / `VINYL_PORT` | `0.0.0.0` / `8080` | Listen address |
| `VINYL_SILENCE_DB` | `-48` | Silence threshold (also in the settings) |
| `VINYL_AUTO_RETURN` | off | Turntable lifts the arm at the end of a side (also in the settings) |
| – | 2 min | Silence before a side end (settings only: 2, 3 or 5 minutes) |
| `VINYL_SETTINGS_FILE` | `data/settings.json` | Where settings and keys are stored (mode 600); the collection (`history.db`, `covers/`) lives next to it |
| `VINYL_DEMO_AUDIO` | – | Loop a local MP3 as a fake live stream — no Pi needed |
| `VINYL_RECOGNITION` | – | `demo` returns a fixed fake track for UI work |

API keys can also come from `VINYL_AUDD_TOKEN`, `VINYL_ACRCLOUD_HOST`,
`VINYL_ACRCLOUD_KEY`, `VINYL_ACRCLOUD_SECRET` and `VINYL_ACOUSTID_KEY`.
Forgot the admin password? `.venv/bin/python settings.py reset-password`.

## Development

No Pi required — demo mode loops any MP3 as if it were the turntable:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
VINYL_DEMO_AUDIO=~/Music/some.mp3 VINYL_RECOGNITION=demo .venv/bin/python app.py
.venv/bin/python -m pytest
```

There is no build step; the frontend is plain ES modules with a pinned,
vendored three.js.

```
app.py                     Flask: status API, stream proxy, settings & auth API
recognition.py             listener: pauses, run-out detection, services, covers
history.py                 the record collection (SQLite)
tracklist.py               following a record side by its MusicBrainz track list
memory.py                  the song memory: audio fingerprints, learning and matching
settings.py                settings file and admin password
templates/                 dashboard, settings page, shared settings panel
static/js/main.js          dashboard wiring: player, status, dialog, fullscreen
static/js/settings.js      settings UI
static/js/dashboard/       player, VU meters, status, notifications, collection
static/js/turntable/       the 3D deck
  ├─ index.js              scene and the turntable's mechanics
  ├─ parts.js              plinth, platter, record, tonearm, controls
  ├─ textures.js           procedural vinyl, brushed metal, record label
  ├─ studio.js             renderer, studio lighting, shadows
  ├─ orbit.js              camera controls
  └─ tour.js               the camera tour's shot list
tests/                     pytest suite (API, settings, listener, services, collection)
deploy/vinyl.service       systemd unit
```

In the browser console, `document.querySelector('#stage').vinyl` exposes the
scene, camera, mechanics and the tour (`tour.jump(shot)`) for debugging.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) — next up: cuts in the camera tour
that land on the beat, and HTTPS so phone notifications work.

## License

[MIT](LICENSE). Third-party components are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The interface is in German.

The quality bar was inspired by
[thebuggeddev/vinyl](https://github.com/thebuggeddev/vinyl); no code or
assets were taken from it.
