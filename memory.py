"""VINYL's own memory of your records: audio fingerprints of songs it has heard.

Once a song is known for sure (a recognition service named it, or the track list
did and the song's length matched), VINYL stores fingerprints of the whole song.
The next time the record is played it recognises the song by itself: free,
offline, and with the exact position in the song.

The fingerprints are the classic landmark kind: peaks in the spectrogram, paired
into hashes of (frequency, frequency, time distance). A match is many hashes that
agree on the same time offset between the stored song and what is playing now.
"""
from __future__ import annotations

import base64
import io
import logging
import zlib
import threading
import time
import wave

import numpy as np

log = logging.getLogger('vinyl.memory')

RATE = 16000
N_FFT = 1024
HOP = 256
FPS = RATE / HOP                     # 62.5 spectrogram frames per second
F_LO, F_HI = 20, 320                 # FFT bins ≈ 310 Hz … 5 kHz: where vinyl music lives, below the hiss
PEAK_T, PEAK_F = 10, 12              # neighbourhood (frames, bins) a peak must dominate
PEAKS_PER_SECOND = 18
FAN_OUT = 4                          # partners per anchor peak
DT_MIN, DT_MAX = 2, 63               # frames between paired peaks

SCHEMA = """
CREATE TABLE IF NOT EXISTS fingerprints (
    hash INTEGER NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    t INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS fingerprints_hash ON fingerprints(hash);
CREATE INDEX IF NOT EXISTS fingerprints_track ON fingerprints(track_id);
CREATE TABLE IF NOT EXISTS remembered (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    length REAL,
    learned_at REAL NOT NULL,
    covered REAL
);
"""
EXPORT_FORMAT = 'vinyl-memory/2'
# everything a fingerprint depends on: files from another setting can't be matched
FINGERPRINT = {'rate': RATE, 'n_fft': N_FFT, 'hop': HOP, 'bins': [F_LO, F_HI], 'peak': [PEAK_T, PEAK_F],
               'per_second': PEAKS_PER_SECOND, 'fan_out': FAN_OUT, 'dt': [DT_MIN, DT_MAX]}
COMPLETE = 0.85          # share of a song that counts as learned completely
MIN_GAIN = 15            # seconds of new material worth extending a song for


# ── fingerprinting ───────────────────────────────────────────────────────────

def _max_filter(a: np.ndarray, size: int, axis: int) -> np.ndarray:
    out = a.copy()
    for shift in range(1, size + 1):
        out = np.maximum(out, np.roll(a, shift, axis=axis))
        out = np.maximum(out, np.roll(a, -shift, axis=axis))
    return out


def peaks(pcm: np.ndarray) -> list[tuple[int, int]]:
    """Spectrogram peaks as (frame, bin), strongest few per second."""
    if len(pcm) < N_FFT:
        return []
    frames = 1 + (len(pcm) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(frames)[:, None]
    window = np.hanning(N_FFT).astype(np.float32)
    spec = np.abs(np.fft.rfft(pcm[idx] * window, axis=1))[:, F_LO:F_HI]
    spec = np.log1p(spec)
    local = _max_filter(_max_filter(spec, PEAK_F, axis=1), PEAK_T, axis=0)
    floor = np.median(spec) + 1.0
    t, f = np.nonzero((spec == local) & (spec > floor))
    if not len(t):
        return []
    strength = spec[t, f]
    # keep the strongest peaks, spread evenly over time
    keep = []
    seconds = int(frames / FPS) + 1
    for s in range(seconds):
        lo, hi = s * FPS, (s + 1) * FPS
        sel = np.nonzero((t >= lo) & (t < hi))[0]
        if len(sel):
            keep.extend(sel[np.argsort(strength[sel])[::-1][:PEAKS_PER_SECOND]])
    keep = np.array(sorted(keep, key=lambda i: (t[i], f[i])))
    return [(int(t[i]), int(f[i]) + F_LO) for i in keep]


def hashes(pcm: np.ndarray, t0: int = 0) -> list[tuple[int, int]]:
    """(hash, frame) pairs; frame counted from t0. hash = f1 << 15 | f2 << 6 | dt."""
    pts = peaks(pcm)
    out = []
    for i, (t1, f1) in enumerate(pts):
        partners = 0
        for t2, f2 in pts[i + 1:]:
            dt = t2 - t1
            if dt < DT_MIN:
                continue
            if dt > DT_MAX or partners >= FAN_OUT:
                break
            out.append(((f1 << 15) | (f2 << 6) | dt, t0 + t1))
            partners += 1
    return out


def pcm_from_bytes(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype='<i2').astype(np.float32) / 32768.0


def pcm_from_wav(wav: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(wav)) as w:
        return pcm_from_bytes(w.readframes(w.getnframes()))


# ── export encoding ──────────────────────────────────────────────────────────
# Sorted by time, a song's prints compress best when split into their parts:
# time steps (mostly 0–3 frames) and the hash's two frequencies and distance.

def pack(prints: np.ndarray) -> bytes:
    """(hash, t) rows → compressed bytes: t steps, f1, f2 (uint32/uint16 streams) and dt (uint8)."""
    prints = prints[np.lexsort((prints[:, 0], prints[:, 1]))].astype(np.int64)
    h = prints[:, 0]
    streams = (np.diff(prints[:, 1], prepend=0).astype('<u4'), (h >> 15).astype('<u2'),
               ((h >> 6) & 511).astype('<u2'), (h & 63).astype('u1'))
    return zlib.compress(b''.join(a.tobytes() for a in streams), 6)


def unpack(raw: bytes) -> np.ndarray:
    n = len(raw) // 9                    # 4 + 2 + 2 + 1 bytes per print
    if n * 9 != len(raw):
        raise ValueError('broken prints')
    steps = np.frombuffer(raw, '<u4', n, 0).astype(np.int64)
    f1 = np.frombuffer(raw, '<u2', n, 4 * n).astype(np.int64)
    f2 = np.frombuffer(raw, '<u2', n, 6 * n).astype(np.int64)
    dt = np.frombuffer(raw, 'u1', n, 8 * n).astype(np.int64)
    return np.stack([(f1 << 15) | (f2 << 6) | dt, np.cumsum(steps)], axis=1)


# ── storage and matching ─────────────────────────────────────────────────────

class SongMemory:
    """Fingerprints live next to the collection (same SQLite database), so removing
    or moving songs there keeps the memory consistent."""

    def __init__(self, history, min_matches: int = 20):
        self.history = history
        self.db, self.lock = history.db, history.lock
        self.min_matches = min_matches
        with self.lock, self.db:
            self.db.executescript(SCHEMA)
            columns = {r[1] for r in self.db.execute('PRAGMA table_info(remembered)')}
            if 'covered' not in columns:          # added later: how much of the song is known
                self.db.execute('ALTER TABLE remembered ADD COLUMN covered REAL')
            for (track_id,) in self.db.execute('SELECT track_id FROM remembered WHERE covered IS NULL').fetchall():
                self._update_covered(track_id)
            if 'packed' not in columns:           # added later: the song's prints, ready for export
                self.db.execute('ALTER TABLE remembered ADD COLUMN packed BLOB')
            for (track_id,) in self.db.execute('SELECT track_id FROM remembered WHERE packed IS NULL').fetchall():
                self._update_packed(track_id)

    def _update_packed(self, track_id: int):
        prints = np.array(self.db.execute('SELECT hash, t FROM fingerprints WHERE track_id = ?', (track_id,)).fetchall(),
                          dtype=np.int64).reshape(-1, 2)
        self.db.execute('UPDATE remembered SET packed = ? WHERE track_id = ?', (pack(prints), track_id))

    def _seconds(self, track_id: int) -> set[int]:
        return {r[0] for r in self.db.execute(
            'SELECT DISTINCT CAST(t / ? AS INTEGER) FROM fingerprints WHERE track_id = ?', (FPS, track_id))}

    def _update_covered(self, track_id: int) -> float:
        covered = float(len(self._seconds(track_id)))
        self.db.execute('UPDATE remembered SET covered = ? WHERE track_id = ?', (covered, track_id))
        return covered

    def coverage(self, track_id: int) -> float | None:
        """Share of the song the memory knows (0…1), None if it doesn't know the song."""
        with self.lock:
            row = self.db.execute('SELECT covered, length FROM remembered WHERE track_id = ?', (track_id,)).fetchone()
        if not row:
            return None
        covered, length = row
        return min(1.0, (covered or 0) / length) if length else 1.0

    def knows(self, track_id: int) -> bool:
        with self.lock:
            return bool(self.db.execute('SELECT 1 FROM remembered WHERE track_id = ?', (track_id,)).fetchone())

    def learn(self, track_id: int, prints: list[tuple[int, int]], length: float | None) -> str | None:
        """Store a song's fingerprints (t = frames from the start of the song).
        'learned' for a new song, 'extended' when a partly known song got more material
        (e.g. heard from the start this time), else None."""
        prints = [(h, t) for h, t in prints if t >= 0]
        if len(prints) < 200:
            return None
        new_seconds = {int(t / FPS) for _, t in prints}
        with self.lock, self.db:
            row = self.db.execute('SELECT length FROM remembered WHERE track_id = ?', (track_id,)).fetchone()
            if row:
                if len(new_seconds - self._seconds(track_id)) < MIN_GAIN:
                    return None
                # the new recording replaces the stretch it covers; the rest of the old one stays
                lo, hi = min(t for _, t in prints), max(t for _, t in prints)
                self.db.execute('DELETE FROM fingerprints WHERE track_id = ? AND t BETWEEN ? AND ?', (track_id, lo, hi))
            self.db.executemany('INSERT INTO fingerprints (hash, track_id, t) VALUES (?, ?, ?)',
                                [(h, track_id, t) for h, t in prints])
            if row:
                self.db.execute('UPDATE remembered SET length = COALESCE(length, ?), learned_at = ? WHERE track_id = ?',
                                (length, time.time(), track_id))
            else:
                self.db.execute('INSERT INTO remembered (track_id, length, learned_at) VALUES (?, ?, ?)',
                                (track_id, length, time.time()))
            self._update_covered(track_id)
            self._update_packed(track_id)
        return 'extended' if row else 'learned'

    def match(self, prints: list[tuple[int, int]], query_seconds: float | None = None) -> tuple[int, float, int] | None:
        """(track_id, seconds into the song at the end of the query, score) or None.
        query_seconds: length of the query audio, for an exact position."""
        if not prints:
            return None
        query: dict[int, list[int]] = {}
        for h, t in prints:
            query.setdefault(h, []).append(t)
        votes: dict[tuple[int, int], int] = {}
        keys = list(query)
        with self.lock:
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                rows = self.db.execute(
                    f'SELECT hash, track_id, t FROM fingerprints WHERE hash IN ({",".join("?" * len(chunk))})', chunk)
                for h, track_id, t_db in rows:
                    for t_q in query[h]:
                        # same song, same alignment: the offset agrees (±1 frame of jitter)
                        key = (track_id, (t_db - t_q) // 2)
                        votes[key] = votes.get(key, 0) + 1
        if not votes:
            return None
        ranked = sorted(votes.items(), key=lambda kv: -kv[1])
        (track_id, delta_bin), score = ranked[0]
        neighbours = votes.get((track_id, delta_bin - 1), 0) + votes.get((track_id, delta_bin + 1), 0)
        score += neighbours
        runner_up = next((v for (tid, _), v in ranked if tid != track_id), 0)
        if score < self.min_matches or score < 2 * runner_up:
            return None
        query_end = query_seconds * FPS if query_seconds else max(t for _, t in prints)
        position = (delta_bin * 2 + query_end) / FPS
        return track_id, position, score

    def describe(self, track_id: int) -> dict | None:
        with self.lock:
            row = self.db.execute(
                'SELECT t.title, a.artist, a.title AS album, a.year, r.length FROM tracks t '
                'JOIN albums a ON a.id = t.album_id JOIN remembered r ON r.track_id = t.id WHERE t.id = ?',
                (track_id,)).fetchone()
        return dict(row) if row else None

    def songs(self) -> list[dict]:
        """Every learned song with how much of it is known, most recently learned first."""
        with self.lock:
            rows = self.db.execute(
                'SELECT r.track_id, r.length, r.covered, r.learned_at, t.title, t.album_id, a.artist, '
                'a.title AS album, a.year, a.cover_type, COALESCE(a.cover_at, a.first_played) AS cover_at FROM remembered r JOIN tracks t ON t.id = r.track_id '
                'JOIN albums a ON a.id = t.album_id ORDER BY r.learned_at DESC').fetchall()
        return [{'id': r['track_id'], 'title': r['title'], 'artist': r['artist'], 'album': r['album'],
                 'album_id': r['album_id'], 'year': r['year'], 'length': r['length'], 'learned_at': r['learned_at'],
                 'share': round(min(1.0, (r['covered'] or 0) / r['length']), 3) if r['length'] else 1.0,
                 'complete': not r['length'] or (r['covered'] or 0) / r['length'] >= COMPLETE,
                 'cover': f'api/collection/{r["album_id"]}/cover?v={int(r["cover_at"] * 1e6)}' if r['cover_type'] else None}
                for r in rows]

    def unlearned(self) -> list[dict]:
        """Songs of the collection the memory doesn't know yet, most recently played first."""
        with self.lock:
            rows = self.db.execute(
                'SELECT t.id, t.title, t.album_id, t.last_played, a.artist, a.title AS album, a.year, a.cover_type, '
                'COALESCE(a.cover_at, a.first_played) AS cover_at FROM tracks t JOIN albums a ON a.id = t.album_id '
                'WHERE t.id NOT IN (SELECT track_id FROM remembered) ORDER BY t.last_played DESC').fetchall()
        return [{'id': r['id'], 'title': r['title'], 'artist': r['artist'], 'album': r['album'],
                 'album_id': r['album_id'], 'year': r['year'], 'last_played': r['last_played'],
                 'cover': f'api/collection/{r["album_id"]}/cover?v={int(r["cover_at"] * 1e6)}' if r['cover_type'] else None}
                for r in rows]

    def forget(self, track_id: int) -> bool:
        with self.lock, self.db:
            self.db.execute('DELETE FROM fingerprints WHERE track_id = ?', (track_id,))
            return bool(self.db.execute('DELETE FROM remembered WHERE track_id = ?', (track_id,)).rowcount)

    # ── export / import: a backup, or a record package to share ──────────────
    def export(self) -> dict:
        with self.lock:      # packed when learned: no need to read 100 000s of prints now
            packed = dict(self.db.execute('SELECT track_id, packed FROM remembered').fetchall())
        songs, covers = [], {}
        for song in self.songs():
            if not packed.get(song['id']):
                continue
            songs.append({k: song[k] for k in ('title', 'artist', 'album', 'year', 'length', 'learned_at')}
                         | {'prints': base64.b64encode(packed[song['id']]).decode()})
            if song['cover'] and song['album_id'] not in covers:
                image = self.history.cover(song['album_id'])
                if image:
                    covers[song['album_id']] = {'artist': song['artist'], 'album': song['album'], 'type': image[1],
                                                'data': base64.b64encode(image[0]).decode()}
        return {'format': EXPORT_FORMAT, 'fingerprint': FINGERPRINT, 'exported_at': time.time(),
                'songs': songs, 'covers': list(covers.values())}

    def import_(self, data: dict) -> dict:
        """Learn the songs of an export; songs known already are completed where the file knows more."""
        if not isinstance(data, dict) or data.get('format') not in (EXPORT_FORMAT, 'vinyl-memory/1'):
            raise ValueError('Not a VINYL memory file')
        if data.get('fingerprint') != FINGERPRINT:
            raise ValueError('The file comes from a VINYL version with different fingerprints')
        covers = {}
        for c in data.get('covers') or []:
            try:
                covers[(c['artist'], c['album'])] = (base64.b64decode(c['data']), str(c['type']))
            except (KeyError, TypeError, ValueError):
                continue
        result = {'learned': 0, 'extended': 0, 'skipped': 0}
        for song in data.get('songs') or []:
            try:
                title, artist, album = str(song['title']), str(song['artist']), str(song.get('album') or '')
                raw = zlib.decompress(base64.b64decode(song['prints']))
                prints = unpack(raw) if data['format'] == EXPORT_FORMAT else np.frombuffer(raw, dtype='<u4').reshape(-1, 2)
                length = float(song['length']) if song.get('length') else None
            except (KeyError, TypeError, ValueError, zlib.error):
                result['skipped'] += 1
                continue
            track_id = self.history.ensure_track(artist, album, title, song.get('year'), covers.get((artist, album)))
            outcome = self.learn(track_id, [(int(h), int(t)) for h, t in prints], length)
            result[outcome or 'skipped'] += 1
        return result

    def song_count(self) -> int:
        with self.lock:
            return self.db.execute('SELECT COUNT(*) FROM remembered').fetchone()[0]

    def stats(self) -> dict:
        with self.lock:
            songs = self.db.execute('SELECT COUNT(*) FROM remembered').fetchone()[0]
            prints = self.db.execute('SELECT COUNT(*) FROM fingerprints').fetchone()[0]
        return {'songs': songs, 'fingerprints': prints}


class SegmentRecorder:
    """Fingerprints everything the listener hears, in blocks, and keeps the current
    song's prints until it is clear which song it was."""

    BLOCK = 5 * RATE          # fingerprint every 5 s of audio …
    CONTEXT = 1 * RATE        # … with 1 s of overlap so peaks at block edges aren't lost
    MAX_SECONDS = 20 * 60     # a song longer than this is not kept

    def __init__(self):
        self.audio = bytearray()
        self.samples = 0          # samples heard since start
        self.done = 0             # samples already fingerprinted
        self.prints: list[tuple[int, int]] = []   # (hash, absolute frame)
        self.start_frame = 0
        self.lock = threading.Lock()

    def feed(self, pcm_bytes: bytes):
        self.audio.extend(pcm_bytes)
        self.samples += len(pcm_bytes) // 2
        if self.samples - self.done < self.BLOCK:
            return
        # the last BLOCK + CONTEXT samples, fingerprinted; keep only anchors in the new part
        need = (self.samples - self.done + self.CONTEXT) * 2
        block = pcm_from_bytes(bytes(self.audio[-need:]))
        first_sample = self.samples - len(block)
        new_from = (self.done - first_sample) / HOP
        found = [(h, int(first_sample / HOP) + t) for h, t in hashes(block) if t >= new_from]
        with self.lock:
            self.prints.extend(found)
            cap = int(self.MAX_SECONDS * FPS)
            if self.prints and self.prints[-1][1] - self.start_frame > cap:
                self.prints = [p for p in self.prints if p[1] >= self.prints[-1][1] - cap]
        self.done = self.samples
        del self.audio[:-self.CONTEXT * 2]     # keep only the overlap

    def frame_at(self, seconds_ago: float) -> int:
        return int((self.samples - seconds_ago * RATE) / HOP)

    def start(self, seconds_ago: float = 0.0):
        """A new song began `seconds_ago`: from here on, prints belong to it."""
        with self.lock:
            self.start_frame = self.frame_at(seconds_ago)
            self.prints = [p for p in self.prints if p[1] >= self.start_frame]

    def take(self, origin_frame: int | None = None) -> list[tuple[int, int]]:
        """The current song's prints, relative to the song's real start (origin_frame,
        e.g. derived from the position a recognition service reported); clears the recorder."""
        origin = self.start_frame if origin_frame is None else origin_frame
        with self.lock:
            out = [(h, t - origin) for h, t in self.prints if t >= max(self.start_frame, origin)]
            self.prints = []
            return out
