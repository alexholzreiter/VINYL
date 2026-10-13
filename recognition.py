"""Track recognition for the live turntable stream.

A background thread decodes the stream with ffmpeg, watches the level for the
short silences between songs and, shortly after a new song starts, sends a
snippet to an audio-fingerprinting service. When the service reports the song
length and position, the next lookup is scheduled for the end of the song, so
an LP side costs only a handful of requests.

Nothing leaves the Pi unless a provider is configured.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import logging
import math
import os
import shutil
import subprocess
import threading
import time
import wave
from array import array
from collections import deque
from dataclasses import dataclass, field, asdict

import requests

log = logging.getLogger('vinyl.recognition')

SAMPLE_RATE = 16000
FRAME_SECONDS = 0.1
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_SECONDS)
SNIPPET_SECONDS = 12
USER_AGENT = os.environ.get('VINYL_USER_AGENT', 'VINYL-turntable-dashboard/1.0')


# ── data ─────────────────────────────────────────────────────────────────────

@dataclass
class Track:
    title: str
    artist: str
    album: str | None = None
    year: str | None = None
    duration: float | None = None      # seconds
    offset: float | None = None        # position in the song when the snippet ended
    cover_url: str | None = None
    provider: str = ''
    recognized_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return f'{self.artist}\u0000{self.title}'.casefold()

    def public(self) -> dict:
        data = asdict(self)
        data.pop('cover_url')
        return data


def wav_bytes(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def rms_dbfs(pcm: bytes) -> float:
    samples = array('h', pcm)
    if not samples:
        return -120.0
    power = sum(s * s for s in samples) / len(samples)
    return 10 * math.log10(power / 32768 ** 2) if power else -120.0


def parse_timecode(value: str | None) -> float | None:
    """'01:23' or '1:02:03' → seconds."""
    if not value:
        return None
    try:
        parts = [float(p) for p in value.split(':')]
    except ValueError:
        return None
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds


# ── level detection ──────────────────────────────────────────────────────────

class LevelDetector:
    """Turns a stream of frame levels into 'track_start' and 'stopped' events.

    Vinyl never goes fully quiet (surface noise sits around −60…−50 dBFS), so
    "silence" means below a threshold for a moment, not digital zero.
    """

    def __init__(self, threshold_db: float = -48.0, gap_seconds: float = 1.2,
                 confirm_seconds: float = 2.0, stop_seconds: float = 20.0):
        self.threshold = threshold_db
        self.gap_frames = round(gap_seconds / FRAME_SECONDS)
        self.confirm_frames = round(confirm_seconds / FRAME_SECONDS)
        self.stop_frames = round(stop_seconds / FRAME_SECONDS)
        self.quiet = 0
        self.loud = 0
        self.armed = True           # the first sound we hear counts as a track start
        self.stopped = True

    def feed(self, level_db: float) -> str | None:
        if level_db < self.threshold:
            self.quiet += 1
            self.loud = 0
            if self.quiet >= self.gap_frames:
                self.armed = True
            if self.quiet == self.stop_frames and not self.stopped:
                self.stopped = True
                return 'stopped'
            return None
        self.loud += 1
        if self.loud >= self.confirm_frames:
            self.quiet = 0
            if self.armed:
                self.armed = False
                self.stopped = False
                return 'track_start'
        return None


# ── providers ────────────────────────────────────────────────────────────────

class Provider:
    name = 'base'

    def identify(self, wav: bytes) -> Track | None:
        raise NotImplementedError


class AuddProvider(Provider):
    """https://docs.audd.io — matches snippets from anywhere in a song."""
    name = 'audd'
    url = 'https://api.audd.io/'

    def __init__(self, token: str, session: requests.Session | None = None):
        self.token = token
        self.http = session or requests.Session()

    def identify(self, wav: bytes) -> Track | None:
        r = self.http.post(self.url, timeout=20,
                           data={'api_token': self.token, 'return': 'apple_music,spotify'},
                           files={'file': ('snippet.wav', wav, 'audio/wav')})
        r.raise_for_status()
        return self.parse(r.json())

    @staticmethod
    def parse(payload: dict) -> Track | None:
        if payload.get('status') != 'success':
            raise RuntimeError(payload.get('error', {}).get('error_message', 'AudD error'))
        result = payload.get('result')
        if not result:
            return None
        apple = result.get('apple_music') or {}
        spotify = result.get('spotify') or {}
        duration = None
        if apple.get('durationInMillis'):
            duration = apple['durationInMillis'] / 1000
        elif spotify.get('duration_ms'):
            duration = spotify['duration_ms'] / 1000
        cover = None
        if apple.get('artwork', {}).get('url'):
            cover = apple['artwork']['url'].replace('{w}', '600').replace('{h}', '600')
        elif spotify.get('album', {}).get('images'):
            cover = spotify['album']['images'][0]['url']
        return Track(
            title=result.get('title', ''), artist=result.get('artist', ''),
            album=result.get('album') or None,
            year=(result.get('release_date') or '')[:4] or None,
            duration=duration, offset=parse_timecode(result.get('timecode')),
            cover_url=cover, provider='AudD',
        )


class AcrCloudProvider(Provider):
    """https://docs.acrcloud.com — identify API with HMAC-signed requests."""
    name = 'acrcloud'

    def __init__(self, host: str, key: str, secret: str, session: requests.Session | None = None):
        self.url = f'https://{host.removeprefix("https://").rstrip("/")}/v1/identify'
        self.key, self.secret = key, secret
        self.http = session or requests.Session()

    def sign(self, timestamp: str) -> str:
        message = '\n'.join(['POST', '/v1/identify', self.key, 'audio', '1', timestamp])
        digest = hmac.new(self.secret.encode(), message.encode(), hashlib.sha1).digest()
        return base64.b64encode(digest).decode()

    def identify(self, wav: bytes) -> Track | None:
        ts = str(int(time.time()))
        r = self.http.post(self.url, timeout=20, files={'sample': ('snippet.wav', wav, 'audio/wav')}, data={
            'access_key': self.key, 'sample_bytes': str(len(wav)), 'timestamp': ts,
            'signature': self.sign(ts), 'data_type': 'audio', 'signature_version': '1',
        })
        r.raise_for_status()
        return self.parse(r.json())

    @staticmethod
    def parse(payload: dict) -> Track | None:
        code = payload.get('status', {}).get('code')
        if code == 1001:                       # no result
            return None
        if code != 0:
            raise RuntimeError(payload.get('status', {}).get('msg', 'ACRCloud error'))
        music = (payload.get('metadata', {}).get('music') or [None])[0]
        if not music:
            return None
        return Track(
            title=music.get('title', ''),
            artist=', '.join(a['name'] for a in music.get('artists', []) if a.get('name')),
            album=(music.get('album') or {}).get('name'),
            year=(music.get('release_date') or '')[:4] or None,
            duration=(music.get('duration_ms') or 0) / 1000 or None,
            offset=(music.get('play_offset_ms') or 0) / 1000 or None,
            provider='ACRCloud',
        )


class DemoProvider(Provider):
    """Offline stand-in so the UI can be developed without an account."""
    name = 'demo'
    cover = (b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600">'
             b'<rect width="600" height="600" fill="#1d3b4a"/>'
             b'<circle cx="300" cy="300" r="230" fill="none" stroke="#e8b04a" stroke-width="40"/>'
             b'<circle cx="300" cy="300" r="140" fill="#c4452f"/>'
             b'<rect x="60" y="470" width="480" height="40" fill="#f2e6cf"/></svg>', 'image/svg+xml')

    def identify(self, wav: bytes) -> Track | None:
        return Track(title='Night Groove', artist='The Demo Ensemble', album='Side A Sessions',
                     year='1977', duration=240, offset=SNIPPET_SECONDS, provider='Demo')


def provider_from_env(env=os.environ) -> Provider | None:
    choice = env.get('VINYL_RECOGNITION', '').strip().lower()
    if not choice:
        # enable automatically when credentials are present
        choice = 'audd' if env.get('VINYL_AUDD_TOKEN') else 'acrcloud' if env.get('VINYL_ACRCLOUD_KEY') else 'off'
    if choice == 'audd' and env.get('VINYL_AUDD_TOKEN'):
        return AuddProvider(env['VINYL_AUDD_TOKEN'])
    if choice == 'acrcloud' and all(env.get(k) for k in ('VINYL_ACRCLOUD_HOST', 'VINYL_ACRCLOUD_KEY', 'VINYL_ACRCLOUD_SECRET')):
        return AcrCloudProvider(env['VINYL_ACRCLOUD_HOST'], env['VINYL_ACRCLOUD_KEY'], env['VINYL_ACRCLOUD_SECRET'])
    if choice == 'demo':
        return DemoProvider()
    if choice != 'off':
        log.warning('Recognition provider %r is not configured completely; recognition is off', choice)
    return None


# ── cover art ────────────────────────────────────────────────────────────────

def find_cover(track: Track, http: requests.Session) -> tuple[bytes, str] | None:
    """Cover from the provider, else MusicBrainz + Cover Art Archive."""
    urls = [track.cover_url] if track.cover_url else []
    if not urls and track.album:
        try:
            r = http.get('https://musicbrainz.org/ws/2/release-group/', timeout=8,
                         headers={'User-Agent': USER_AGENT},
                         params={'fmt': 'json', 'limit': 1,
                                 'query': f'releasegroup:"{track.album}" AND artist:"{track.artist}"'})
            r.raise_for_status()
            groups = r.json().get('release-groups', [])
            if groups and groups[0].get('score', 0) >= 85:
                urls.append(f'https://coverartarchive.org/release-group/{groups[0]["id"]}/front-500')
        except (requests.RequestException, ValueError) as err:
            log.info('MusicBrainz lookup failed: %s', err)
    for url in urls:
        try:
            r = http.get(url, timeout=10, headers={'User-Agent': USER_AGENT})
            r.raise_for_status()
            ctype = r.headers.get('Content-Type', 'image/jpeg').split(';')[0]
            if ctype.startswith('image/') and len(r.content) < 5_000_000:
                return r.content, ctype
        except requests.RequestException as err:
            log.info('Cover download failed: %s', err)
    return None


# ── service ──────────────────────────────────────────────────────────────────

class Scheduler:
    """Decides when to ask the provider. Pure logic, driven by a clock."""

    def __init__(self, delay_after_start: float = SNIPPET_SECONDS + 1, min_interval: float = 30,
                 retry_delays: tuple[float, ...] = (45, 90, 180), recheck: float = 180, end_margin: float = 8):
        self.delay_after_start = delay_after_start
        self.min_interval = min_interval
        self.retry_delays = retry_delays
        self.recheck = recheck
        self.end_margin = end_margin
        self.due: float | None = None
        self.last_request = -math.inf
        self.misses = 0

    def track_started(self, now: float):
        self.misses = 0
        self.due = now + self.delay_after_start

    def stopped(self):
        self.due = None

    def should_request(self, now: float) -> bool:
        return self.due is not None and now >= self.due and now - self.last_request >= self.min_interval

    def requested(self, now: float):
        self.last_request = now
        self.due = None

    def result(self, now: float, track: Track | None):
        if track is None:
            # unknown pressing: retry a few times, then wait for the next gap
            self.due = now + self.retry_delays[self.misses] if self.misses < len(self.retry_delays) else None
            self.misses += 1
            return
        self.misses = 0
        if track.duration and track.offset is not None and track.duration > track.offset:
            self.due = now + (track.duration - track.offset) + self.end_margin
        else:
            self.due = now + self.recheck

    def failed(self, now: float):
        self.due = now + self.retry_delays[-1]


class RecognitionService:
    def __init__(self, source: str, provider: Provider | None, *, loop_file: bool = False,
                 ffmpeg: str | None = None, detector: LevelDetector | None = None,
                 scheduler: Scheduler | None = None):
        self.source = source
        self.loop_file = loop_file
        self.provider = provider
        self.ffmpeg = ffmpeg or shutil.which('ffmpeg')
        self.detector = detector or LevelDetector(threshold_db=float(os.environ.get('VINYL_SILENCE_DB', -48)))
        self.scheduler = scheduler or Scheduler()
        self.http = requests.Session()
        self.buffer: deque[bytes] = deque(maxlen=round(SNIPPET_SECONDS / FRAME_SECONDS))
        self.lock = threading.Lock()
        self.track: Track | None = None
        self.cover: tuple[bytes, str] | None = None
        self.state = 'off' if provider is None else 'starting'
        self.error: str | None = None
        self.busy = False
        self._stop = threading.Event()

    # public, thread-safe snapshot for the API
    def snapshot(self) -> dict:
        with self.lock:
            track = self.track.public() if self.track else None
            if track and self.cover:
                track['cover'] = f'api/cover?v={int(self.track.recognized_at)}'
            return {'state': self.state, 'provider': self.provider.name if self.provider else None,
                    'track': track, 'error': self.error}

    def cover_image(self) -> tuple[bytes, str] | None:
        with self.lock:
            return self.cover

    def start(self):
        if self.provider is None:
            return
        if not self.ffmpeg:
            self._set(state='error', error='ffmpeg nicht gefunden')
            log.error('Recognition needs ffmpeg on PATH')
            return
        threading.Thread(target=self._run, name='vinyl-recognition', daemon=True).start()

    def stop(self):
        self._stop.set()

    def _set(self, **values):
        with self.lock:
            for k, v in values.items():
                setattr(self, k, v)

    def _command(self) -> list[str]:
        cmd = [self.ffmpeg, '-nostdin', '-loglevel', 'error']
        if self.loop_file:
            cmd += ['-re', '-stream_loop', '-1']
        else:
            cmd += ['-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_delay_max', '10']
        return cmd + ['-i', self.source, '-vn', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 's16le', '-']

    def _run(self):
        backoff = 2
        while not self._stop.is_set():
            self._set(state='listening', error=None)
            try:
                with subprocess.Popen(self._command(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                    frame_bytes = FRAME_SAMPLES * 2
                    while not self._stop.is_set():
                        chunk = proc.stdout.read(frame_bytes)
                        if len(chunk) < frame_bytes:
                            break
                        backoff = 2
                        self._on_frame(chunk, time.monotonic())
                    proc.terminate()
            except OSError as err:
                log.warning('ffmpeg failed: %s', err)
            if self._stop.is_set():
                return
            self._set(state='offline')
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 60)

    def _on_frame(self, pcm: bytes, now: float):
        self.buffer.append(pcm)
        event = self.detector.feed(rms_dbfs(pcm))
        if event == 'track_start':
            self.scheduler.track_started(now)
        elif event == 'stopped':
            self.scheduler.stopped()
            self._set(track=None, cover=None)
        if not self.busy and self.scheduler.should_request(now):
            self.scheduler.requested(now)
            snippet = wav_bytes(b''.join(self.buffer))
            self.busy = True
            threading.Thread(target=self._identify, args=(snippet,), daemon=True).start()

    def _identify(self, snippet: bytes):
        self._set(state='identifying')
        try:
            track = self.provider.identify(snippet)
        except Exception as err:      # provider/network errors must never kill the listener
            log.warning('Recognition failed: %s', err)
            self.scheduler.failed(time.monotonic())
            self._set(state='listening', error=str(err)[:200])
            self.busy = False
            return
        self.scheduler.result(time.monotonic(), track)
        if track is None:
            self._set(state='listening', error=None)
        elif self.track and track.key == self.track.key:
            # same song confirmed: keep track and cover, refresh the timing
            with self.lock:
                self.track.duration, self.track.offset = track.duration, track.offset
                self.state, self.error = 'listening', None
        else:
            cover = self.provider.cover if isinstance(self.provider, DemoProvider) else find_cover(track, self.http)
            self._set(state='listening', error=None, track=track, cover=cover)
            log.info('Now playing: %s – %s', track.artist, track.title)
        self.busy = False
