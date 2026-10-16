"""Listening to the turntable stream: pauses, side ends and track recognition.

A background thread decodes the stream with ffmpeg. Locally, on the Pi, it
tracks the level to tell music from pauses, and recognises the run-out groove
by its once-per-revolution click. Only while music plays, and shortly after a
new song has started, it asks the configured recognition services in order,
falling through to the next one when a service has no match, no quota left or
is misconfigured.

Nothing leaves the Pi unless a service is configured and music is playing.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from array import array
from collections import deque
from dataclasses import dataclass, field, asdict
from statistics import median

import requests

log = logging.getLogger('vinyl.recognition')

SAMPLE_RATE = 16000
PLAN_CHECK_SECONDS = 14      # into a song predicted by the track list, the memory checks it
FRAME_SECONDS = 0.1
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_SECONDS)
BUFFER_SECONDS = 30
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


_BRACKETS = re.compile(r'\s*[\(\[][^)\]]*[\)\]]')


def norm_title(text: str | None) -> str:
    from tracklist import norm
    return norm(text)


def same_song(a: 'Track', b: 'Track') -> bool:
    """Services disagree on artists ("Henry Jackman" vs "SCEA") and editions
    ("(Remastered)"); the title is what identifies a song on the record."""
    norm = lambda t: re.sub(r'[^\w]+', ' ', _BRACKETS.sub('', t or '').casefold()).strip()
    return bool(norm(a.title)) and norm(a.title) == norm(b.title)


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


# ── level & run-out detection ────────────────────────────────────────────────

class LevelDetector:
    """Turns frame levels into 'track_start' and 'paused' events.

    Vinyl never goes fully quiet (surface noise sits around −60…−45 dBFS), so
    "silence" means below a threshold for a moment, not digital zero.
    """

    def __init__(self, threshold_db: float = -48.0, gap_seconds: float = 2.0,
                 confirm_seconds: float = 2.0, pause_seconds: float = 25.0):
        # pause_seconds is long on purpose: classical and soundtrack records have quiet
        # passages that dip below the threshold for many seconds
        self.threshold = threshold_db
        self.gap_frames = round(gap_seconds / FRAME_SECONDS)
        self.confirm_frames = round(confirm_seconds / FRAME_SECONDS)
        self.pause_frames = round(pause_seconds / FRAME_SECONDS)
        self.quiet = 0
        self.loud = 0
        self.armed = True           # the first sound we hear counts as a track start
        self.paused = True

    @property
    def silent(self) -> bool:
        return self.quiet >= self.gap_frames

    def feed(self, level_db: float) -> str | None:
        if level_db < self.threshold:
            self.quiet += 1
            self.loud = 0
            if self.quiet >= self.gap_frames:
                self.armed = True
            if self.quiet == self.pause_frames and not self.paused:
                self.paused = True
                return 'paused'
            return None
        self.loud += 1
        if self.loud >= self.confirm_frames:
            self.quiet = 0
            if self.armed:
                self.armed = False
                self.paused = False
                return 'track_start'
        return None


class RunoutDetector:
    """Spots the locked run-out groove: a click repeating once per revolution.

    Keeps a 10 ms peak envelope of the last 9 s (five revolutions at 33⅓) and
    looks for a chain of clicks exactly one revolution apart (1.8 s at 33⅓,
    1.33 s at 45 rpm, ±5 %). Dust crackle in between is fine; random pops,
    a lone pair 1.8 s apart and drum beats in a quiet passage don't qualify.
    """
    STEP = 0.01
    WINDOWS = {33: (1.71, 1.89), 45: (1.27, 1.40)}

    def __init__(self, seconds: float = 9, min_clicks: int = 4, max_density: float = 3):
        self.envelope: deque[int] = deque(maxlen=round(seconds / self.STEP))
        self.min_clicks = min_clicks      # at least this many clicks in a row, one revolution apart
        self.max_density = max_density    # at most this many events per click in the chain

    def reset(self):
        self.envelope.clear()

    def feed(self, pcm: bytes):
        samples = array('h', pcm)
        step = int(SAMPLE_RATE * self.STEP)
        for i in range(0, len(samples) - step + 1, step):
            chunk = samples[i:i + step]
            self.envelope.append(max(max(chunk), -min(chunk)))

    def detect(self) -> int | None:
        env = list(self.envelope)
        n = len(env)
        if n < self.envelope.maxlen:
            return None
        floor = median(env) or 1
        loud = [v > 3 * floor for v in env]
        # one event per click, even if it spans two 10 ms bins
        events = [i for i in range(n) if loud[i] and (i == 0 or not loud[i - 1])]
        if len(events) < self.min_clicks:
            return None
        # Look for a chain of clicks exactly one revolution apart. Dust may add pops in
        # between, but drum beats in a quiet passage come far denser than that.
        hits = set(events)
        def chain(start, lag):
            length, at = 1, start
            while True:
                nxt = next((at + lag + d for d in (0, -1, 1, -2, 2) if at + lag + d in hits), None)
                if nxt is None:
                    return length
                length, at = length + 1, nxt
        best_rpm, best, best_lag = None, 0, 0
        for rpm, (lo, hi) in self.WINDOWS.items():
            for lag in range(round(lo / self.STEP), round(hi / self.STEP) + 1):
                longest = max(chain(e, lag) for e in events)
                if longest > best:
                    best_rpm, best, best_lag = rpm, longest, lag
        if best < self.min_clicks or len(events) > self.max_density * best:
            return None
        # a beat: just as regular at a half, third or quarter of the "revolution"
        if any(max(chain(e, round(best_lag / k)) for e in events) >= best + 2 for k in (2, 3, 4)):
            return None
        return best_rpm


# ── providers ────────────────────────────────────────────────────────────────

class ProviderError(Exception):
    """Something went wrong at the service. `fatal` errors (bad key, quota) back off for hours."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


def http_error(err: requests.HTTPError) -> ProviderError:
    status = err.response.status_code if err.response is not None else 0
    fatal = status in (401, 402, 403, 429)
    return ProviderError(f'HTTP {status}', fatal=fatal)


class Provider:
    name = 'base'
    label = 'Base'
    snippet_seconds = 12

    def identify(self, wav: bytes) -> Track | None:
        raise NotImplementedError


class AuddProvider(Provider):
    """https://docs.audd.io — matches snippets from anywhere in a song."""
    name, label = 'audd', 'AudD'
    url = 'https://api.audd.io/'

    def __init__(self, token: str, session: requests.Session | None = None):
        self.token = token
        self.http = session or requests.Session()

    def identify(self, wav: bytes) -> Track | None:
        try:
            r = self.http.post(self.url, timeout=20,
                               data={'api_token': self.token, 'return': 'apple_music,spotify,deezer'},
                               files={'file': ('snippet.wav', wav, 'audio/wav')})
            r.raise_for_status()
        except requests.HTTPError as err:
            raise http_error(err) from err
        return self.parse(r.json())

    @staticmethod
    def parse(payload: dict) -> Track | None:
        if payload.get('status') != 'success':
            error = payload.get('error', {})
            # 900–904: token missing/invalid, 901/902: limit reached
            fatal = str(error.get('error_code', '')).startswith('90')
            raise ProviderError(error.get('error_message', 'AudD error'), fatal=fatal)
        result = payload.get('result')
        if not result:
            return None
        apple = result.get('apple_music') or {}
        spotify = result.get('spotify') or {}
        deezer = result.get('deezer') or {}
        duration = None
        if apple.get('durationInMillis'):
            duration = apple['durationInMillis'] / 1000
        elif spotify.get('duration_ms'):
            duration = spotify['duration_ms'] / 1000
        elif deezer.get('duration'):
            duration = float(deezer['duration'])
        cover = None
        if apple.get('artwork', {}).get('url'):
            cover = apple['artwork']['url'].replace('{w}', '600').replace('{h}', '600')
        elif spotify.get('album', {}).get('images'):
            cover = spotify['album']['images'][0]['url']
        elif deezer.get('album', {}).get('cover_xl'):
            cover = deezer['album']['cover_xl']
        return Track(
            title=result.get('title', ''), artist=result.get('artist', ''),
            album=result.get('album') or None,
            year=(result.get('release_date') or '')[:4] or None,
            duration=duration, offset=parse_timecode(result.get('timecode')),
            cover_url=cover, provider='AudD',
        )


class AcrCloudProvider(Provider):
    """https://docs.acrcloud.com — identify API with HMAC-signed requests."""
    name, label = 'acrcloud', 'ACRCloud'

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
        try:
            r = self.http.post(self.url, timeout=20, files={'sample': ('snippet.wav', wav, 'audio/wav')}, data={
                'access_key': self.key, 'sample_bytes': str(len(wav)), 'timestamp': ts,
                'signature': self.sign(ts), 'data_type': 'audio', 'signature_version': '1',
            })
            r.raise_for_status()
        except requests.HTTPError as err:
            raise http_error(err) from err
        return self.parse(r.json())

    @staticmethod
    def parse(payload: dict) -> Track | None:
        status = payload.get('status', {})
        code = status.get('code')
        if code == 1001:                       # no result
            return None
        if code != 0:
            # 3001 missing key, 3003 limit exceeded, 3014 invalid signature, 3015 quota
            raise ProviderError(status.get('msg', 'ACRCloud error'), fatal=str(code).startswith('30'))
        music = (payload.get('metadata', {}).get('music') or [None])[0]
        if not music:
            return None
        deezer_album = (music.get('external_metadata', {}).get('deezer') or {}).get('album', {}).get('id')
        return Track(
            title=music.get('title', ''),
            artist=', '.join(a['name'] for a in music.get('artists', []) if a.get('name')),
            album=(music.get('album') or {}).get('name'),
            year=(music.get('release_date') or '')[:4] or None,
            duration=(music.get('duration_ms') or 0) / 1000 or None,
            offset=(music.get('play_offset_ms') or 0) / 1000 or None,
            cover_url=f'https://api.deezer.com/album/{deezer_album}/image?size=xl' if deezer_album else None,
            provider='ACRCloud',
        )


class AcoustidProvider(Provider):
    """https://acoustid.org/webservice — free, open, but built for whole files.

    The server only compares fingerprints whose track length is within
    ±30 s of the length we send, and we don't know the length of a song we
    are hearing for the first time. So we try a few typical lengths. This is
    experimental: it works best right after a song starts, which is exactly
    when we capture.
    """
    name, label = 'acoustid', 'AcoustID'
    snippet_seconds = 30
    url = 'https://api.acoustid.org/v2/lookup'
    guesses = (180, 240, 300, 360, 420)       # with ±30 s this covers 2:30 – 7:30

    def __init__(self, key: str, fpcalc: str | None = None, session: requests.Session | None = None):
        self.key = key
        self.fpcalc = fpcalc or shutil.which('fpcalc')
        self.http = session or requests.Session()

    def fingerprint(self, wav: bytes) -> str:
        if not self.fpcalc:
            raise ProviderError('fpcalc is missing (package libchromaprint-tools)', fatal=True)
        with tempfile.NamedTemporaryFile(suffix='.wav') as f:
            f.write(wav)
            f.flush()
            out = subprocess.run([self.fpcalc, '-json', '-length', str(self.snippet_seconds), f.name],
                                 capture_output=True, text=True, timeout=30)
        # fpcalc exits non-zero on a harmless "end of file" decode warning while still
        # printing a valid fingerprint, so trust the output rather than the exit code
        try:
            return json.loads(out.stdout)['fingerprint']
        except (ValueError, KeyError):
            raise ProviderError(f'fpcalc could not read the snippet: {out.stderr.strip()[:120]}')

    def identify(self, wav: bytes) -> Track | None:
        fingerprint = self.fingerprint(wav)
        for i, duration in enumerate(self.guesses):
            if i:
                time.sleep(0.35)               # AcoustID allows 3 requests per second
            try:
                r = self.http.post(self.url, timeout=15, data={
                    'client': self.key, 'duration': duration, 'fingerprint': fingerprint,
                    'maxdurationdiff': 30, 'meta': 'recordings releasegroups compress',
                })
                r.raise_for_status()
            except requests.HTTPError as err:
                raise http_error(err) from err
            track = self.parse(r.json())
            if track:
                return track
        return None

    @staticmethod
    def parse(payload: dict, min_score: float = 0.5) -> Track | None:
        if payload.get('status') != 'ok':
            error = payload.get('error', {})
            # code 4: invalid API key
            raise ProviderError(error.get('message', 'AcoustID error'), fatal=error.get('code') == 4)
        for result in sorted(payload.get('results', []), key=lambda r: -r.get('score', 0)):
            if result.get('score', 0) < min_score:
                break
            for rec in result.get('recordings', []):
                if not rec.get('title'):
                    continue
                artists = rec.get('artists', [])
                artist = ''.join(a.get('name', '') + a.get('joinphrase', '') for a in artists)
                groups = rec.get('releasegroups', [])
                album = next((g for g in groups if g.get('type') == 'Album'), groups[0] if groups else {})
                return Track(title=rec['title'], artist=artist, album=album.get('title'),
                             duration=rec.get('duration'), provider='AcoustID')
        return None


class DemoProvider(Provider):
    """Offline stand-in so the UI can be developed without an account."""
    name, label = 'demo', 'Demo'
    cover = (b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600">'
             b'<rect width="600" height="600" fill="#1d3b4a"/>'
             b'<circle cx="300" cy="300" r="230" fill="none" stroke="#e8b04a" stroke-width="40"/>'
             b'<circle cx="300" cy="300" r="140" fill="#c4452f"/>'
             b'<rect x="60" y="470" width="480" height="40" fill="#f2e6cf"/></svg>', 'image/svg+xml')

    def identify(self, wav: bytes) -> Track | None:
        return Track(title='Night Groove', artist='The Demo Ensemble', album='Side A Sessions',
                     year='1977', duration=240, provider='Demo')


class MemoryProvider(Provider):
    """VINYL's own memory of songs it has heard before (memory.py): free and offline."""
    name, label = 'memory', 'Gedächtnis'
    free = True

    def __init__(self, memory):
        self.memory = memory

    def identify(self, wav: bytes) -> Track | None:
        from memory import hashes, pcm_from_wav, RATE
        pcm = pcm_from_wav(wav)
        found = self.memory.match(hashes(pcm), query_seconds=len(pcm) / RATE)
        if not found:
            return None
        track_id, position, score = found
        info = self.memory.describe(track_id)
        if not info:
            return None
        log.info('Memory: %s – %s at %.0f s (score %d)', info['artist'], info['title'], position, score)
        return Track(title=info['title'], artist=info['artist'], album=info['album'], year=info['year'],
                     duration=info['length'], offset=position, provider='Gedächtnis')


def build_providers(store, env=os.environ, memory=None) -> list[Provider]:
    """Enabled, fully configured providers in the order chosen in the settings;
    the song memory always comes first because it is free."""
    if env.get('VINYL_RECOGNITION', '').strip().lower() == 'demo':
        return [DemoProvider()]
    built = [MemoryProvider(memory)] if memory is not None else []
    for entry in store.providers():
        if not entry['enabled']:
            continue
        pid = entry['id']
        if pid == 'audd' and store.get('audd_token'):
            built.append(AuddProvider(store.get('audd_token')))
        elif pid == 'acrcloud' and all(store.get(k) for k in ('acrcloud_host', 'acrcloud_key', 'acrcloud_secret')):
            built.append(AcrCloudProvider(store.get('acrcloud_host'), store.get('acrcloud_key'), store.get('acrcloud_secret')))
        elif pid == 'acoustid' and store.get('acoustid_key'):
            built.append(AcoustidProvider(store.get('acoustid_key')))
    return built


class ProviderChain:
    """Asks providers in order. Errors put a provider on hold so the next one takes over."""
    HOLD_FATAL = 6 * 3600
    HOLD_TRANSIENT = 10 * 60

    def __init__(self, providers: list[Provider], on_request=None, clock=time.time):
        self.providers = providers
        self.on_request = on_request
        self.clock = clock
        self.hold: dict[str, float] = {}
        self.errors: dict[str, str] = {}

    @property
    def snippet_seconds(self) -> int:
        ready = self.ready()
        return ready[0].snippet_seconds if ready else 12

    def ready(self) -> list[Provider]:
        now = self.clock()
        return [p for p in self.providers if self.hold.get(p.name, 0) <= now]

    def identify(self, pcm: bytes, skip: frozenset[str] = frozenset()) -> Track | None:
        """pcm: the most recent audio; each provider gets the tail it wants.
        skip: labels of providers not to ask (one that just named the wrong song)."""
        failures = 0
        for provider in self.ready():
            if provider.label in skip:
                continue
            snippet = pcm[-provider.snippet_seconds * SAMPLE_RATE * 2:]
            if self.on_request and not getattr(provider, 'free', False):
                self.on_request(provider.name)
            try:
                track = provider.identify(wav_bytes(snippet))
            except ProviderError as err:
                self._fail(provider, str(err), err.fatal)
                failures += 1
                continue
            except (requests.RequestException, ValueError, OSError, subprocess.SubprocessError) as err:
                self._fail(provider, str(err)[:160], False)
                failures += 1
                continue
            self.errors.pop(provider.name, None)
            if track:
                return track
            log.info('%s: no match', provider.label)
        if failures and failures == len(self.providers):
            raise ProviderError('All recognition services report errors')
        return None

    def _fail(self, provider: Provider, message: str, fatal: bool):
        log.warning('%s failed: %s', provider.label, message)
        self.errors[provider.name] = message
        self.hold[provider.name] = self.clock() + (self.HOLD_FATAL if fatal else self.HOLD_TRANSIENT)

    def status(self) -> list[dict]:
        now = self.clock()
        return [{'id': p.name, 'label': p.label,
                 'on_hold_until': self.hold[p.name] if self.hold.get(p.name, 0) > now else None,
                 'error': self.errors.get(p.name)} for p in self.providers]


# ── cover art ────────────────────────────────────────────────────────────────

def _same_artist(a: str, b: str) -> bool:
    a, b = a.casefold(), b.casefold()
    return bool(a and b) and (a in b or b in a)


def _deezer_cover(track: Track, http: requests.Session) -> str | None:
    # Deezer's advanced syntax (artist:"…") returns nothing, so search plainly and check the artist
    r = http.get('https://api.deezer.com/search', timeout=8,
                 params={'q': f'{track.artist} {track.title}', 'limit': 5})
    r.raise_for_status()
    for hit in r.json().get('data') or []:
        if _same_artist(hit.get('artist', {}).get('name', ''), track.artist):
            return hit.get('album', {}).get('cover_xl')
    return None


def _itunes_cover(track: Track, http: requests.Session) -> str | None:
    r = http.get('https://itunes.apple.com/search', timeout=8, params={
        'term': f'{track.artist} {track.title}', 'media': 'music', 'entity': 'song', 'limit': 1})
    r.raise_for_status()
    hits = r.json().get('results') or []
    art = hits[0].get('artworkUrl100') if hits else None
    return art.replace('100x100bb', '600x600bb') if art else None


def _musicbrainz_cover(track: Track, http: requests.Session) -> str | None:
    if not track.album:
        return None
    r = http.get('https://musicbrainz.org/ws/2/release-group/', timeout=8, headers={'User-Agent': USER_AGENT},
                 params={'fmt': 'json', 'limit': 1,
                         'query': f'releasegroup:"{track.album}" AND artist:"{track.artist}"'})
    r.raise_for_status()
    groups = r.json().get('release-groups', [])
    if groups and groups[0].get('score', 0) >= 85:
        return f'https://coverartarchive.org/release-group/{groups[0]["id"]}/front-500'
    return None


COVER_SOURCES = (_deezer_cover, _itunes_cover, _musicbrainz_cover)


def find_cover(track: Track, http: requests.Session) -> tuple[bytes, str] | None:
    """Cover from the recognition service, else Deezer, iTunes, MusicBrainz – first one that works."""
    def candidates():
        if track.cover_url:
            yield 'provider', track.cover_url
        for source in COVER_SOURCES:
            try:
                url = source(track, http)
            except (requests.RequestException, ValueError, KeyError, IndexError) as err:
                log.info('Cover lookup via %s failed: %s', source.__name__, err)
                continue
            if url:
                yield source.__name__, url

    for source, url in candidates():
        try:
            r = http.get(url, timeout=10, headers={'User-Agent': USER_AGENT})
            r.raise_for_status()
        except requests.RequestException as err:
            log.info('Cover download from %s failed: %s', source, err)
            continue
        ctype = r.headers.get('Content-Type', 'image/jpeg').split(';')[0]
        if ctype.startswith('image/') and 0 < len(r.content) < 5_000_000:
            log.info('Cover for %s – %s from %s', track.artist, track.title, source)
            return r.content, ctype
    log.info('No cover found for %s – %s', track.artist, track.title)
    return None


def cover_candidates(artist: str, album: str, songs: list[str], http: requests.Session,
                     limit: int = 8) -> list[dict]:
    """Covers to choose from when the automatic one is wrong: the records that contain
    most of this album's songs (checked against their track lists) come first."""
    deezer: dict[int, int] = {}          # Deezer album id → how often the searches found it
    found: list[dict] = []

    def safely(lookup, *args):
        try:
            return lookup(*args)
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as err:
            log.info('Cover search failed: %s', err)

    def by_song(song):
        r = http.get('https://api.deezer.com/search', timeout=8, params={'q': f'{artist} {song}', 'limit': 15})
        r.raise_for_status()
        for hit in r.json().get('data') or []:
            if _same_artist(hit.get('artist', {}).get('name', ''), artist) and hit.get('album', {}).get('id'):
                deezer[hit['album']['id']] = deezer.get(hit['album']['id'], 0) + 1

    def by_name():
        r = http.get('https://api.deezer.com/search/album', timeout=8, params={'q': f'{artist} {album}', 'limit': 6})
        r.raise_for_status()
        for rec in r.json().get('data') or []:
            if _same_artist(rec.get('artist', {}).get('name', ''), artist) and rec.get('id'):
                deezer.setdefault(rec['id'], 0)

    def deezer_album(album_id):
        r = http.get(f'https://api.deezer.com/album/{album_id}', timeout=8)
        r.raise_for_status()
        data = r.json()
        on_record = {norm_title(t.get('title')) for t in (data.get('tracks') or {}).get('data') or []}
        found.append({'title': data.get('title', ''), 'url': data.get('cover_xl'),
                      'year': (data.get('release_date') or '')[:4] or None, 'source': 'Deezer',
                      'songs': sum(1 for song in set(map(norm_title, songs))
                                   # "Ganz Wien - 2022 Remaster" is the same song
                                   if any(t == song or t.startswith(song + ' ') for t in on_record))})

    def itunes_albums():
        r = http.get('https://itunes.apple.com/search', timeout=8, params={
            'term': f'{artist} {album}', 'media': 'music', 'entity': 'album', 'limit': 6})
        r.raise_for_status()
        for rec in r.json().get('results') or []:
            art = rec.get('artworkUrl100')
            if art and _same_artist(rec.get('artistName', ''), artist):
                found.append({'title': rec.get('collectionName', ''), 'url': art.replace('100x100bb', '600x600bb'),
                              'year': (rec.get('releaseDate') or '')[:4] or None, 'source': 'Apple Music', 'songs': 0})

    for song in songs[:6]:
        safely(by_song, song)
    safely(by_name)
    for album_id in sorted(deezer, key=lambda i: -deezer[i])[:10]:     # most promising first
        safely(deezer_album, album_id)
    safely(itunes_albums)
    best: dict[str, dict] = {}
    for offer in found:               # one offer per record name: the one with most songs
        key = norm_title(offer['title'])
        if offer['url'] and (key not in best or offer['songs'] > best[key]['songs']):
            best[key] = offer
    # among equals, studio records before live recordings
    live = re.compile(r'\blive\b', re.I)
    return sorted(best.values(), key=lambda o: (-o['songs'], bool(live.search(o['title']))))[:limit]


def download_cover(url: str, http: requests.Session) -> tuple[bytes, str] | None:
    try:
        r = http.get(url, timeout=10, headers={'User-Agent': USER_AGENT})
        r.raise_for_status()
    except requests.RequestException as err:
        log.info('Cover download failed: %s', err)
        return None
    ctype = r.headers.get('Content-Type', 'image/jpeg').split(';')[0]
    return (r.content, ctype) if ctype.startswith('image/') and 0 < len(r.content) < 5_000_000 else None


# ── scheduling ───────────────────────────────────────────────────────────────

class Scheduler:
    """Decides when to ask the providers. Pure logic, driven by a clock."""

    def __init__(self, min_interval: float = 30, retry_delays: tuple[float, ...] = (30, 60, 120),
                 recheck: float = 180, end_margin: float = 8):
        self.min_interval = min_interval
        self.retry_delays = retry_delays
        self.recheck = recheck
        self.end_margin = end_margin
        self.due: float | None = None
        self.last_request = -math.inf
        self.misses = 0

    def track_started(self, now: float, snippet_seconds: float = 12):
        self.misses = 0
        self.due = now + snippet_seconds + 1

    def stopped(self):
        self.due = None

    def should_request(self, now: float) -> bool:
        return self.due is not None and now >= self.due and now - self.last_request >= self.min_interval

    def requested(self, now: float):
        self.last_request = now
        self.due = None

    def result(self, now: float, track: Track | None):
        if track is None:
            # not found: retry soon, then keep checking every few minutes, because on records
            # whose songs run into each other there is no gap to tell us a new song began
            delay = self.retry_delays[self.misses] if self.misses < len(self.retry_delays) else self.recheck
            self.due = now + delay
            self.misses += 1
            return
        self.misses = 0
        if track.duration and track.offset is not None and track.duration > track.offset:
            self.due = now + (track.duration - track.offset) + self.end_margin
        else:
            self.due = now + self.recheck

    def failed(self, now: float):
        self.due = now + self.retry_delays[-1]


# ── service ──────────────────────────────────────────────────────────────────

class TurntableListener:
    """Background listener. `source` is what the turntable is doing:
    starting | music | paused | side_end | offline."""

    def __init__(self, source: str, *, loop_file: bool = False, ffmpeg: str | None = None,
                 threshold_db: float = -48.0, providers: list[Provider] | None = None,
                 on_request=None, scheduler: Scheduler | None = None, state_dir: str | os.PathLike | None = None,
                 auto_return: bool = False, min_side_seconds: float = 240, on_track=None,
                 side_end_seconds: float = 120, plan_fetcher=None, memory=None, cover_lookup=None,
                 on_retract=None):
        self.stream_url = source
        # The song memory (memory.py) learns every song that is known for sure and
        # recognises it by itself the next time; cover_lookup finds covers in the collection.
        self.memory = memory
        self.cover_lookup = cover_lookup
        if memory is not None:
            from memory import SegmentRecorder
            self.recorder = SegmentRecorder()
        else:
            self.recorder = None
        self._song_origin: float | None = None      # monotonic time the current song began
        self.last_learned: dict | None = None
        self._known_cache: tuple[str, bool] | None = None
        self._segment_start: float | None = None
        # Following the record's track list (tracklist.py): after one recognised song the
        # rest of the side is known, so the paid services are only asked again when
        # something doesn't add up (new side, length mismatch, unknown record).
        self.plan_fetcher = plan_fetcher
        self.plan = None
        self.plan_index: int | None = None
        self.plan_start: float | None = None
        self.plan_confirmed = False
        self._plan_tried: set[str] = set()
        self._plan_checked = True     # the song memory has checked the track list's current song
        self._last_loud: float | None = None   # when the music was last above the silence threshold
        self._confirmations = 0       # later recognitions that named the same song again
        self._skip: frozenset[str] = frozenset()   # providers that named the current song wrongly
        self._plan_distrusted: set[str] = set()   # releases whose order turned out not to match the record
        self.on_track = on_track     # called with (track, cover) for every newly recognised song
        self.on_retract = on_retract  # called with a track that was counted by mistake
        # Turntables with auto-return lift the arm at the end of a side, so there is no
        # run-out click; a long enough stretch of music followed by a pause means "side over".
        self.auto_return = auto_return
        self.min_side_seconds = min_side_seconds
        self.music_seconds = 0.0     # music heard since the side started
        self.state_dir = state_dir
        self.loop_file = loop_file
        self.ffmpeg = ffmpeg or shutil.which('ffmpeg')
        self.detector = LevelDetector(threshold_db=threshold_db)
        self.runout = RunoutDetector()
        self.scheduler = scheduler or Scheduler()
        self.on_request = on_request
        self.chain = ProviderChain(providers or [], on_request)
        self.http = requests.Session()
        self.buffer: deque[bytes] = deque(maxlen=round(BUFFER_SECONDS / FRAME_SECONDS))
        self.levels: deque[float] = deque(maxlen=10)
        self.quiet_levels: deque[float] = deque(maxlen=900)   # the current silent stretch, for the log
        # A side end needs a long, unbroken silence (run-out click or auto-return alike):
        # quiet passages in music are much shorter, and a false alarm is worse than a late one.
        self.side_end_frames = round(side_end_seconds / FRAME_SECONDS)
        self.lock = threading.Lock()
        self.source = 'starting'
        self.rpm: int | None = None
        self.track: Track | None = None
        self.cover: tuple[bytes, str] | None = None
        self.cover_edits = 0          # the owner chose another cover for the current record
        self.identifying = False
        self.error: str | None = None
        self.track_started_at: float | None = None
        # When the shown track stops being the one on the platter: it was heard at
        # `track_heard_at` (monotonic); a later song start or its expected end
        # (`track_ends_at`, monotonic) means a new, not yet recognised song is playing.
        self.track_heard_at: float | None = None
        self.track_ends_at: float | None = None
        self._frames = 0
        self._runout_hits = 0
        self._stop = threading.Event()
        self._restore()

    # ── last track survives restarts ─────────────────────────────────────────
    RESTORE_MAX_AGE = 30 * 60

    def _state_paths(self):
        base = os.fspath(self.state_dir)
        return os.path.join(base, 'nowplaying.json'), os.path.join(base, 'cover.bin')

    def _persist(self):
        if not self.state_dir:
            return
        meta_path, cover_path = self._state_paths()
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            with self.lock:
                track, cover = self.track, self.cover
            meta = {'track': asdict(track) if track else None, 'cover_type': cover[1] if cover else None}
            with open(meta_path + '.tmp', 'w') as f:
                json.dump(meta, f)
            os.replace(meta_path + '.tmp', meta_path)
            if cover:
                with open(cover_path, 'wb') as f:
                    f.write(cover[0])
        except OSError as err:
            log.warning('Could not save the current track: %s', err)

    def _restore(self):
        if not self.state_dir:
            return
        meta_path, cover_path = self._state_paths()
        try:
            with open(meta_path) as f:
                meta = json.load(f)
            data = meta.get('track')
            if not data or time.time() - data.get('recognized_at', 0) > self.RESTORE_MAX_AGE:
                return
            self.track = Track(**data)
            if meta.get('cover_type'):
                with open(cover_path, 'rb') as f:
                    self.cover = (f.read(), meta['cover_type'])
        except (OSError, ValueError, TypeError):
            pass

    # ── configuration (called from the settings page) ─────────────────────────
    def configure(self, providers: list[Provider], threshold_db: float, auto_return: bool = False,
                  side_end_seconds: float = 120):
        with self.lock:
            self.chain = ProviderChain(providers, self.on_request)
            self.detector.threshold = threshold_db
            self.auto_return = auto_return
            self.side_end_frames = round(side_end_seconds / FRAME_SECONDS)
            self.error = None
            if providers and self.source == 'music' and not self.track:
                # newly configured: identify the song that is already playing
                self.scheduler.track_started(time.monotonic(), self.chain.snippet_seconds)

    def forget_memory_cache(self):
        """The memory changed from outside (import, forget): look the current song up again."""
        self._known_cache = None

    def replace_cover(self, cover: tuple[bytes, str]):
        """The owner picked another cover for the record that is playing."""
        with self.lock:
            self.cover = cover
            self.cover_edits += 1
        self._persist()

    # ── public, thread-safe snapshots ─────────────────────────────────────────
    def snapshot(self) -> dict:
        with self.lock:
            level = round(10 * math.log10(sum(10 ** (l / 10) for l in self.levels) / len(self.levels)), 1) \
                if self.levels else None
            track = self.track.public() if self.track else None
            if track:
                track['current'] = self.is_current()
            if track and self.cover:
                track['cover'] = f'api/cover?v={int(self.track.recognized_at)}.{self.cover_edits}'
            if not self.chain.providers:
                state = 'off'
            elif self.identifying:
                state = 'identifying'
            elif self.source == 'music':
                state = 'listening'
            else:
                state = 'idle'        # paused, side end, offline: nothing is sent
            memory_info = self._memory_info()
            return {
                'source': self.source, 'rpm': self.rpm, 'level': level,
                'recognition': {'state': state, 'track': track, 'error': self.error,
                                'providers': self.chain.status(), 'memory': memory_info},
            }

    def _memory_info(self) -> dict | None:
        """What the song memory does with the current song:
        known (learned completely) | partial (learning the rest) | learning | idle."""
        if not self.memory:
            return None
        from memory import COMPLETE
        track = self.track
        share = None              # how much of the song the memory knows
        if track:
            key = f'{track.artist}\u0000{track.title}'
            if self._known_cache and self._known_cache[0] == key:
                share = self._known_cache[1]
            else:
                track_id = self.memory.history.track_id(track)
                share = self.memory.coverage(track_id) if track_id else None
                self._known_cache = (key, share)
        complete = share is not None and share >= COMPLETE
        listening = bool(track and self.source == 'music' and self.is_current() and self._song_origin is not None
                         and track.provider not in ('AcoustID', 'Demo'))
        state = ('known' if complete else
                 'partial' if share is not None and listening else
                 'learning' if listening and track.provider != 'Gedächtnis' else
                 'known' if share is not None else 'idle')
        return {'state': state, 'share': None if share is None else round(share, 2),
                'songs': self.memory.song_count(), 'last_learned': self.last_learned}

    def cover_image(self) -> tuple[bytes, str] | None:
        with self.lock:
            return self.cover

    # ── thread ───────────────────────────────────────────────────────────────
    def start(self):
        if not self.ffmpeg:
            log.error('ffmpeg not found; pause, side-end and track recognition are unavailable')
            self._set(source='offline', error='ffmpeg not found')
            return
        threading.Thread(target=self._run, name='vinyl-listener', daemon=True).start()

    def stop(self):
        self._stop.set()

    def _set(self, **values):
        with self.lock:
            for k, v in values.items():
                setattr(self, k, v)

    def _song_still_running(self, now: float) -> bool:
        """A recognised song whose known length says it can't be over yet."""
        return bool(self.track and self.track_ends_at and self.is_current(now)
                    and self.track_ends_at - now > 15)

    def _change(self, source: str, rpm: int | None = None):
        if source != self.source:
            how = f' ({rpm} rpm run-out)' if rpm else ' (auto-return)' if source == 'side_end' else ''
            quiet = ''
            if source in ('paused', 'side_end') and self.quiet_levels:
                q = sorted(self.quiet_levels)
                spread = (sum((x - median(q)) ** 2 for x in q) / len(q)) ** 0.5
                quiet = (f'; silence {len(q) * FRAME_SECONDS:.0f} s: min {q[0]:.1f}, median {median(q):.1f}, '
                         f'max {q[-1]:.1f} dBFS, spread {spread:.1f} dB')
            log.info('Turntable: %s%s after %.0f s of music on this side%s', source, how, self.music_seconds, quiet)
        self._set(source=source, rpm=rpm)

    def _command(self) -> list[str]:
        cmd = [self.ffmpeg, '-nostdin', '-loglevel', 'error']
        if self.loop_file:
            cmd += ['-re', '-stream_loop', '-1']
        else:
            cmd += ['-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_delay_max', '10']
        return cmd + ['-i', self.stream_url, '-vn', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 's16le', '-']

    def _run(self):
        backoff = 2
        while not self._stop.is_set():
            try:
                with subprocess.Popen(self._command(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                    frame_bytes = FRAME_SAMPLES * 2
                    while not self._stop.is_set():
                        chunk = proc.stdout.read(frame_bytes)
                        if len(chunk) < frame_bytes:
                            break
                        backoff = 2
                        self.on_frame(chunk, time.monotonic())
                    proc.terminate()
            except OSError as err:
                log.warning('ffmpeg failed: %s', err)
            if self._stop.is_set():
                return
            self._set(source='offline', rpm=None)
            self.scheduler.stopped()
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 60)

    def on_frame(self, pcm: bytes, now: float):
        level = rms_dbfs(pcm)
        self.buffer.append(pcm)
        if self.recorder:
            self.recorder.feed(pcm)
        with self.lock:
            self.levels.append(level)
        event = self.detector.feed(level)

        if self.source == 'music' and not self.detector.silent:
            self.music_seconds += FRAME_SECONDS
        if level >= self.detector.threshold:
            self._last_loud = now
        if level < self.detector.threshold:
            self.quiet_levels.append(level)
        elif self.detector.loud >= self.detector.confirm_frames:
            self.quiet_levels.clear()

        if event == 'track_start' and self._plan_active():
            if self._plan_gap(now):
                event = None          # a quiet moment inside the song, not a new song
        if event == 'track_start':
            # the song began when the music came back, which the detector confirms 2 s later
            self._song_boundary(now, now - self.detector.confirm_frames * FRAME_SECONDS)
            self.runout.reset()
            self.track_started_at = now
            self.scheduler.track_started(now, self.chain.snippet_seconds)
            if self.source == 'side_end':
                self.music_seconds = 0.0     # the record was turned over
            self._change(source='music', rpm=None)
        elif event == 'paused':
            if self._song_still_running(now):
                log.info('Quiet for %.0f s, but %s is still running: no pause', self.detector.quiet * FRAME_SECONDS,
                         self.track.title)
            else:
                self.scheduler.stopped()
                self.plan_confirmed = False
                self._song_boundary(now, None)
                self._change(source='paused')
        elif (self.source == 'music' and self.detector.quiet >= self.detector.pause_frames
              and not self._song_still_running(now)):
            # still silent after the recognised song's expected end: now it is a pause
            self.scheduler.stopped()
            self.plan_confirmed = False
            self._song_boundary(now, None)
            self._change(source='paused')
        elif (self.source == 'paused' and self.auto_return and self.music_seconds >= self.min_side_seconds
              and self.detector.quiet >= self.side_end_frames):
            self._change(source='side_end', rpm=None)
        elif self.source in ('starting', 'offline') and self.detector.quiet >= self.detector.pause_frames:
            self._change(source='paused')

        # The run-out click only matters once the music has really stopped (a confirmed
        # pause, not a quiet passage), and it must be heard on two checks in a row.
        if self.detector.silent:
            self.runout.feed(pcm)
            self._frames += 1
            if self._frames % 10 == 0 and self.source == 'paused':
                rpm = self.runout.detect()
                self._runout_hits = self._runout_hits + 1 if rpm else 0
                if rpm and self._runout_hits >= 2 and self.detector.quiet >= self.side_end_frames:
                    self.scheduler.stopped()
                    self._change(source='side_end', rpm=rpm)
        else:
            self._frames = 0
            self._runout_hits = 0

        # Songs that run into each other: move on when the listed length is over.
        if self._plan_active() and not self.detector.silent:
            length = self.plan.tracks[self.plan_index].length
            if length and now > self.plan_start + length + 4:
                self._plan_advance(self.plan_start + length, now, validated=False)

        # The track list may be of another pressing: let the (free) memory check its guess.
        if (self._plan_active() and not self._plan_checked and not self.identifying and not self.detector.silent
                and now - self.plan_start >= PLAN_CHECK_SECONDS):
            self._plan_checked = True
            if self._memory_provider():
                self.identifying = True
                threading.Thread(target=self._check_plan, args=(b''.join(self.buffer), now - self.plan_start, now),
                                 daemon=True).start()

        # Never ask a service during a pause or between songs, nor while the track list knows the song.
        if (self.source == 'music' and not self.detector.silent and not self.identifying
                and not self._plan_active()
                and self.chain.ready() and self.scheduler.should_request(now)):
            self.scheduler.requested(now)
            elapsed = now - self.track_started_at if self.track_started_at else None
            self.identifying = True
            threading.Thread(target=self._identify, args=(b''.join(self.buffer), elapsed, now), daemon=True).start()

    # ── following the track list ─────────────────────────────────────────────
    def _plan_active(self) -> bool:
        return bool(self.plan and self.plan_confirmed and self.plan_index is not None and self.source == 'music')

    def _plan_gap(self, now: float) -> bool:
        """A gap was heard while following the track list. True if it is to be ignored."""
        length = self.plan.tracks[self.plan_index].length
        elapsed = now - self.plan_start
        if length and elapsed < length - 20:
            if elapsed < 25:
                self.plan_start = now - 2       # the song actually began here: resync
            self.track_heard_at = now           # still the same song
            return True
        if length and elapsed > length + 20:
            # the record is not what the list says (other pressing, other record): ask a service
            log.info('Track list out of step (%.0f s instead of %.0f s): asking a service again', elapsed, length)
            self.plan_confirmed = False
            return False
        self._plan_advance(now - 2, now, validated=True)
        return True                             # handled: no paid request for this song

    def _plan_advance(self, start: float, now: float, validated: bool = False):
        """validated: the previous song ended with a gap where the list said it would."""
        self._song_boundary(now, start, validated, heard_end=validated)
        nxt = self.plan.next_on_side(self.plan_index)
        if nxt is None:
            # music goes on past the last song of the side: not what the list expects
            self.plan_confirmed = False
            self.scheduler.track_started(now, self.chain.snippet_seconds)
            return
        entry = self.plan.tracks[nxt]
        base = self.track
        track = Track(title=entry.title, artist=base.artist if base else self.plan.artist,
                      album=base.album if base else self.plan.album,
                      year=(base.year if base else None) or self.plan.year,
                      duration=entry.length, offset=0.0, provider='Titelliste')
        with self.lock:
            self.plan_index, self.plan_start = nxt, start
            self._plan_checked = False
            self._song_origin = start
            self.track = track
            self.track_heard_at = start
            self.track_started_at = start
            self.track_ends_at = start + entry.length if entry.length else None
            cover = self.cover
        self.scheduler.stopped()
        self._persist()
        log.info('Now playing: %s – %s (track list, side %s)', track.artist, track.title, entry.side)
        if self.on_track:
            try:
                self.on_track(track, cover)
            except Exception as err:
                log.warning('Could not add the song to the collection: %s', err)

    def _memory_provider(self) -> 'MemoryProvider | None':
        return next((p for p in self.chain.providers if isinstance(p, MemoryProvider)), None)

    def _check_plan(self, pcm: bytes, elapsed: float, heard_at: float):
        """Does the memory hear the song the track list expects? Another known song:
        take that one (and resync the list). Nothing, though it knows the expected song
        well: the list is out of step, ask a service."""
        try:
            snippet = pcm[-int(min(elapsed - 1, 12) * SAMPLE_RATE) * 2:]      # only the new song
            found = self._memory_provider().identify(wav_bytes(snippet))
        except Exception as err:
            log.warning('Memory check of the track list failed: %s', err)
            found = None
        expected = self.track
        if not expected or expected.provider != 'Titelliste':
            self._set(identifying=False)
            return
        if found and same_song(found, expected):
            log.info('Memory confirms the track list: %s', expected.title)
            self._set(identifying=False)
            return
        if found:
            log.info('Track list out of step: memory hears %s, not %s – no longer following it',
                     found.title, expected.title)
            with self.lock:
                self.plan_confirmed = False
                self._plan_distrusted.add(self.plan.release_id)
            self._retract(expected)
            self._apply(found, elapsed, heard_at)
            return
        from memory import COMPLETE
        track_id = self.memory.history.track_id(expected)
        share = self.memory.coverage(track_id) if track_id else None
        if share is not None and share >= COMPLETE:
            log.info('Memory knows %s but does not hear it: asking a service, no longer following the list',
                     expected.title)
            with self.lock:
                self.plan_confirmed = False
                self._plan_distrusted.add(self.plan.release_id)
            self._retract(expected)
            self.scheduler.track_started(time.monotonic() - elapsed, self.chain.snippet_seconds)
        self._set(identifying=False)

    def reject(self, recognized_at: float | None = None) -> bool:
        """The listener says the current song was recognised wrongly: forget it (no learning,
        the counted play is taken back) and recognise again without the provider that erred."""
        with self.lock:
            track = self.track
            if not track or (recognized_at is not None and abs((track.recognized_at or 0) - recognized_at) > 0.01):
                return False
            self.track, self.cover = None, None
            self._confirmations = 0
            self._skip = self._skip | {track.provider}
            if track.provider == 'Titelliste' and self.plan:
                self.plan_confirmed = False
                self._plan_distrusted.add(self.plan.release_id)
            ask_again = self.source == 'music' and not self.identifying and bool(self.buffer)
            if ask_again:
                self.identifying = True
        log.info('Rejected %s – %s (%s): recognising again', track.artist, track.title, track.provider)
        self._persist()
        self._retract(track)
        if ask_again:
            now = time.monotonic()
            elapsed = now - self._segment_start if self._segment_start else None
            threading.Thread(target=self._identify, args=(b''.join(self.buffer), elapsed, now), daemon=True).start()
        return True

    def _retract(self, track: 'Track'):
        if self.on_retract:
            try:
                self.on_retract(track)
            except Exception as err:
                log.warning('Could not correct the collection: %s', err)

    # ── song memory: learning ─────────────────────────────────────────────────
    def _song_boundary(self, now: float, start: float | None, validated: bool = False, heard_end: bool = True):
        """A song ended (and maybe another began at `start`): let the memory learn the
        one that ended if it is known for sure, then record the next one.
        heard_end: the song ended in a gap or a pause (not just by the track list's clock)."""
        self._skip = frozenset()          # a new song: every provider may answer again
        if not self.recorder:
            return
        self._learn(now, validated, heard_end)
        self.recorder.start(seconds_ago=max(0.0, now - start) if start else 0.0)
        self._segment_start = start if start else now

    def _learn(self, now: float, validated: bool, heard_end: bool = True):
        track, origin = self.track, self._song_origin
        start_heard = origin is not None and self._segment_start is not None and abs(origin - self._segment_start) < 5
        if start_heard:
            # the end of the gap we heard is a more precise song start than a service's offset
            origin = self._segment_start
        prints = self.recorder.take(None if origin is None else self.recorder.frame_at(max(0.0, now - origin)))
        if not (self.memory and track and prints and origin is not None):
            return
        # only songs that are known for sure: no guesses from the experimental AcoustID,
        # track-list songs only if their length matched. A song the memory named itself
        # (exact position included) may fill in the parts it didn't know yet.
        if track.provider in ('AcoustID', 'Demo') or (track.provider == 'Titelliste' and not validated):
            return
        if self.track_heard_at is None or self._segment_start is None or self.track_heard_at < self._segment_start - 1:
            return      # the recognised song isn't the one that just ended
        # the song as heard: from its start to the last moment above the silence threshold
        end = self._last_loud if heard_end and self._last_loud and self._last_loud > origin else now
        heard = end - origin
        if track.duration and heard > track.duration + max(20.0, 0.15 * track.duration):
            log.info('Not learning %s – %s: played %.0f s, the service said %.0f s', track.artist, track.title,
                     heard, track.duration)
            return
        if track.provider not in ('Titelliste', 'Gedächtnis'):
            # a service's answer is learned only when it is confirmed: the song lasted as long as
            # the service said (gap to gap), or a later recognition named it again
            length_ok = bool(track.duration and start_heard and heard_end
                             and abs(heard - track.duration) <= max(8.0, 0.05 * track.duration))
            if not (length_ok or self._confirmations >= 1):
                log.info('Not learning %s – %s: not confirmed (played %.0f s, service said %s)', track.artist,
                         track.title, heard, f'{track.duration:.0f} s' if track.duration else 'no length')
                return
        track_id = self.memory.history.track_id(track)
        if track_id is None:
            return
        length = track.duration or (now - origin)
        result = self.memory.learn(track_id, prints, length)
        if result:
            share = self.memory.coverage(track_id) or 0
            log.info('Memory %s %s – %s (%d prints, %.0f %% of the song)', result, track.artist, track.title,
                     len(prints), 100 * share)
            self.last_learned = {'title': track.title, 'artist': track.artist, 'at': time.time(),
                                 'extended': result == 'extended', 'share': round(share, 2)}
            self._known_cache = None

    def _follow(self, track: 'Track', start: float):
        """A service recognised `track`, which began at `start`: sync or load the track list."""
        if not track.album:
            return
        if self.plan and self.plan.release_id in self._plan_distrusted:
            return            # another pressing: recognise each song (memory first, it's free)
        if self.plan and norm_title(self.plan.album) == norm_title(track.album):
            index = self.plan.locate(track.title)
            if index is not None:
                self.plan_index, self.plan_start, self.plan_confirmed = index, start, True
                self._plan_checked = True
                return
        if not self.plan_fetcher:
            return
        key = f'{track.artist}\u0000{track.album}'.casefold()
        if key in self._plan_tried:
            return
        self._plan_tried.add(key)

        def load():
            plan = self.plan_fetcher(track)
            if not plan:
                return
            index = plan.locate(track.title)
            if index is None:
                return
            with self.lock:
                self.plan, self.plan_index, self.plan_start, self.plan_confirmed = plan, index, start, True
        threading.Thread(target=load, name='vinyl-tracklist', daemon=True).start()

    def is_current(self, now: float | None = None) -> bool:
        """Is the recognised track still the one playing?"""
        now = time.monotonic() if now is None else now
        if not self.track or self.track_heard_at is None:
            return False          # e.g. restored after a restart: shown as "last recognised"
        if self.track_started_at and self.track_started_at > self.track_heard_at:
            return False          # a new song started after the snippet was taken
        if self.track_ends_at and now > self.track_ends_at + 20:
            return False          # the song must have ended (songs run into each other on some records)
        return True

    @staticmethod
    def _song_start(track: 'Track', heard_at: float, elapsed: float | None) -> float:
        offset = track.offset if track.offset is not None else elapsed
        return heard_at - (offset or 0)

    def _mark_heard(self, track: Track, heard_at: float | None):
        self.track_heard_at = heard_at
        remaining = (track.duration - track.offset) if track.duration and track.offset is not None else None
        # the offset refers to the end of the snippet, i.e. when it was heard
        base = heard_at if heard_at is not None else time.monotonic()
        self.track_ends_at = base + remaining if remaining and remaining > 0 else None

    def _identify(self, pcm: bytes, elapsed: float | None, heard_at: float | None = None):
        heard_at = time.monotonic() if heard_at is None else heard_at
        try:
            track = self.chain.identify(pcm, skip=self._skip)
        except Exception as err:      # provider/network errors must never kill the listener
            log.warning('Recognition failed: %s', err)
            self.scheduler.failed(time.monotonic())
            self._set(error=str(err)[:200], identifying=False)
            return
        if track and track.offset is None and elapsed is not None:
            # we captured right after the gap, so the song position is roughly known
            track.offset = elapsed
        self.scheduler.result(time.monotonic(), track)
        if track is None:
            self._set(error=None, identifying=False)
        else:
            self._apply(track, elapsed, heard_at)

    def _apply(self, track: 'Track', elapsed: float | None, heard_at: float):
        """A recognised song: confirm the current one, or switch to it."""
        if self.track and same_song(track, self.track):
            # same song confirmed: keep track and cover, refresh the timing
            with self.lock:
                self.track.duration, self.track.offset = track.duration, track.offset
                self.error, self.identifying = None, False
                self._confirmations += 1
                self._mark_heard(track, heard_at)
            self._song_origin = self._song_start(track, heard_at, elapsed)
            self._follow(self.track, self._song_origin)
        else:
            if track.provider == 'Demo':
                cover = DemoProvider.cover
            else:
                # the collection already has the cover of a record played before
                cover = (self.cover_lookup(track) if self.cover_lookup else None) or find_cover(track, self.http)
            with self.lock:
                self.track, self.cover, self.error, self.identifying = track, cover, None, False
                self._confirmations = 0
                self._mark_heard(track, heard_at)
            self._persist()
            self._song_origin = self._song_start(track, heard_at, elapsed)
            self._follow(track, self._song_origin)
            log.info('Now playing: %s – %s (%s)', track.artist, track.title, track.provider)
            if self.on_track:
                try:
                    self.on_track(track, cover)
                except Exception as err:     # the collection must never break recognition
                    log.warning('Could not add the song to the collection: %s', err)
