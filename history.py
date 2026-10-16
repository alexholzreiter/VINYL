"""The record collection: every recognised song, grouped into albums, kept on disk.

SQLite (standard library) next to the settings in ``data/``; covers are stored as
files in ``data/covers/``. A song counts as played once per recognition of a
new song, so a confirmation of the same song doesn't count twice.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

SCHEMA = """
CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    year TEXT,
    cover_type TEXT,
    first_played REAL NOT NULL,
    last_played REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    plays INTEGER NOT NULL DEFAULT 0,
    last_played REAL NOT NULL,
    UNIQUE (album_id, key)
);
-- album names the services use for a record the owner filed elsewhere (merged or renamed)
CREATE TABLE IF NOT EXISTS album_aliases (
    key TEXT PRIMARY KEY,
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS plays (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    played_at REAL NOT NULL
);
"""

# "Youthanasia (2004 Remaster)" and "Youthanasia" are the same record on the shelf
EDITION = re.compile(r'\s*[\(\[][^)\]]*(remaster|deluxe|edition|expanded|anniversary|bonus|version)[^)\]]*[\)\]]', re.I)


def normalise(text: str) -> str:
    return ' '.join(EDITION.sub('', text or '').casefold().split())


# "Henry Jackman, Greg Edmonson" and "Henry Jackman" made the same soundtrack twice
CO_ARTISTS = re.compile(r'\s*(,|&|;|/|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|\bx\b)\s*', re.I)


def primary_artist(artist: str) -> str:
    return CO_ARTISTS.split(artist or '')[0].strip() or artist or ''


class History:
    def __init__(self, directory: str | os.PathLike):
        self.dir = Path(directory)
        self.covers = self.dir / 'covers'
        self.lock = threading.Lock()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dir / 'history.db', check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.executescript(SCHEMA)
        columns = {r['name'] for r in self.db.execute('PRAGMA table_info(albums)')}
        if 'cover_at' not in columns:      # added later: when the cover last changed
            self.db.execute('ALTER TABLE albums ADD COLUMN cover_at REAL')
        self._rekey()

    def _rekey(self):
        """Bring stored album keys up to date with key(); merge entries that now collide."""
        with self.lock:
            rows = self.db.execute('SELECT id, key, artist, title FROM albums ORDER BY first_played').fetchall()
        seen: dict[str, int] = {}
        for row in rows:
            new_key = self.key(row['artist'], row['title'])
            if new_key in seen:
                self.merge(row['id'], seen[new_key])
                continue
            seen[new_key] = row['id']
            if new_key != row['key']:
                with self.lock, self.db:
                    self.db.execute('UPDATE albums SET key = ? WHERE id = ?', (new_key, row['id']))
    @staticmethod
    def _album_of(track) -> tuple[str, str, str]:
        artist = track.artist or 'Unbekannt'
        # songs without album info are filed as singles under their own title
        title = EDITION.sub('', track.album or '').strip() or track.title
        return History.key(artist, title), artist, title

    @staticmethod
    def key(artist: str, title: str) -> str:
        return f'{normalise(primary_artist(artist))}\u0000{normalise(title)}'

    def album_id(self, track) -> int | None:
        """The collection entry a track belongs to, if it is already there."""
        with self.lock:
            return self._resolve(track)

    def _resolve(self, track) -> int | None:
        """Same album name, else an album name the owner merged or renamed away, else the
        record this song is already filed on (services name compilations and reissues)."""
        key = self._album_of(track)[0]
        row = self.db.execute('SELECT id FROM albums WHERE key = ?', (key,)).fetchone() \
            or self.db.execute('SELECT album_id AS id FROM album_aliases WHERE key = ?', (key,)).fetchone()
        if not row:
            artist = normalise(primary_artist(track.artist or 'Unbekannt'))
            row = self.db.execute(
                "SELECT t.album_id AS id FROM tracks t JOIN albums a ON a.id = t.album_id "
                "WHERE t.key = ? AND substr(a.key, 1, instr(a.key, char(0)) - 1) = ? "
                "ORDER BY t.plays DESC LIMIT 1", (normalise(track.title), artist)).fetchone()
        return row['id'] if row else None

    def track_id(self, track) -> int | None:
        """The collection's id for this song, if it has been played before."""
        album_id = self.album_id(track)
        if album_id is None:
            return None
        with self.lock:
            row = self.db.execute('SELECT id FROM tracks WHERE album_id = ? AND key = ?',
                                  (album_id, normalise(track.title))).fetchone()
        return row['id'] if row else None

    def ensure_track(self, artist: str, album: str, title: str, year: str | None = None,
                     cover: tuple[bytes, str] | None = None) -> int:
        """The collection's id for a song, adding it (without a play) if it isn't there yet,
        e.g. for songs imported into the memory."""
        song = SimpleNamespace(artist=artist, album=album, title=title, year=year)
        album_key, album_artist, album_title = self._album_of(song)
        now = time.time()
        with self.lock, self.db:
            album_id = self._resolve(song)
            if album_id is None:
                album_id = self.db.execute(
                    'INSERT INTO albums (key, artist, title, year, first_played, last_played) VALUES (?, ?, ?, ?, ?, ?)',
                    (album_key, album_artist, album_title, year, now, now)).lastrowid
            if cover and not self.db.execute('SELECT cover_type FROM albums WHERE id = ?', (album_id,)).fetchone()[0]:
                self._save_cover(album_id, cover)
            self.db.execute('INSERT OR IGNORE INTO tracks (album_id, key, title, plays, last_played) VALUES (?, ?, ?, 0, ?)',
                            (album_id, normalise(title), title, now))
            return self.db.execute('SELECT id FROM tracks WHERE album_id = ? AND key = ?',
                                   (album_id, normalise(title))).fetchone()['id']

    def record(self, track, cover: tuple[bytes, str] | None = None, now: float | None = None) -> int:
        """Count one play of `track` (a recognition.Track). Returns the album id."""
        now = now or time.time()
        album_key, artist, album_title = self._album_of(track)
        with self.lock, self.db:
            known = self._resolve(track)
            row = self.db.execute('SELECT id, cover_type FROM albums WHERE id = ?', (known,)).fetchone() if known else None
            if row:
                album_id = row['id']
                self.db.execute('UPDATE albums SET last_played = ?, year = COALESCE(year, ?) WHERE id = ?',
                                (now, track.year, album_id))
                has_cover = bool(row['cover_type'])
            else:
                album_id = self.db.execute(
                    'INSERT INTO albums (key, artist, title, year, first_played, last_played) VALUES (?, ?, ?, ?, ?, ?)',
                    (album_key, artist, album_title, track.year, now, now)).lastrowid
                has_cover = False
            if cover and not has_cover:
                self._save_cover(album_id, cover)
            track_key = normalise(track.title)
            self.db.execute(
                'INSERT INTO tracks (album_id, key, title, plays, last_played) VALUES (?, ?, ?, 1, ?) '
                'ON CONFLICT (album_id, key) DO UPDATE SET plays = plays + 1, last_played = excluded.last_played',
                (album_id, track_key, track.title, now))
            track_id = self.db.execute('SELECT id FROM tracks WHERE album_id = ? AND key = ?',
                                       (album_id, track_key)).fetchone()['id']
            self.db.execute('INSERT INTO plays (track_id, played_at) VALUES (?, ?)', (track_id, now))
        return album_id

    def _save_cover(self, album_id: int, cover: tuple[bytes, str]):
        data, content_type = cover
        self.covers.mkdir(exist_ok=True)
        (self.covers / str(album_id)).write_bytes(data)
        self.db.execute('UPDATE albums SET cover_type = ?, cover_at = ? WHERE id = ?', (content_type, time.time(), album_id))

    def album_name(self, album_id: int) -> tuple[str, str | None] | None:
        with self.lock:
            row = self.db.execute('SELECT title, year FROM albums WHERE id = ?', (album_id,)).fetchone()
        return (row['title'], row['year']) if row else None

    def set_cover(self, album_id: int, cover: tuple[bytes, str]) -> bool:
        """Replace an album's cover (chosen by the owner)."""
        with self.lock, self.db:
            if not self.db.execute('SELECT 1 FROM albums WHERE id = ?', (album_id,)).fetchone():
                return False
            self._save_cover(album_id, cover)
        return True

    def update_album(self, album_id: int, title: str | None = None, year: str | None = None) -> int | None:
        """Rename an album or fix its year. Returns its id, or the id of the album it was
        merged into because one with that name already exists."""
        with self.lock:
            row = self.db.execute('SELECT * FROM albums WHERE id = ?', (album_id,)).fetchone()
        if not row:
            return None
        title = (title or '').strip() or row['title']
        year = row['year'] if year is None else (year.strip() or None)
        new_key = self.key(row['artist'], title)
        with self.lock:
            twin = self.db.execute('SELECT id FROM albums WHERE key = ? AND id != ?', (new_key, album_id)).fetchone()
        if twin:
            self.merge(album_id, twin['id'])
            return twin['id']
        with self.lock, self.db:
            if new_key != row['key']:
                self._alias(row['key'], album_id)
                self.db.execute('DELETE FROM album_aliases WHERE key = ?', (new_key,))
            self.db.execute('UPDATE albums SET key = ?, title = ?, year = ? WHERE id = ?', (new_key, title, year, album_id))
        return album_id

    def _alias(self, key: str, album_id: int):
        self.db.execute('INSERT OR REPLACE INTO album_aliases (key, album_id) VALUES (?, ?)', (key, album_id))

    def albums(self, limit: int = 100) -> list[dict]:
        """Most recently played first, with play counts and the favourite song."""
        with self.lock:
            albums = self.db.execute(
                'SELECT a.*, SUM(t.plays) AS plays FROM albums a JOIN tracks t ON t.album_id = a.id '
                'GROUP BY a.id ORDER BY a.last_played DESC LIMIT ?', (limit,)).fetchall()
            tracks = self.db.execute(
                'SELECT id, album_id, title, plays, last_played FROM tracks ORDER BY plays DESC, last_played DESC').fetchall()
        with self.lock:
            try:
                remembered = {r[0] for r in self.db.execute('SELECT track_id FROM remembered')}
            except sqlite3.OperationalError:
                remembered = set()      # song memory not enabled
        by_album: dict[int, list[dict]] = {}
        for t in tracks:
            by_album.setdefault(t['album_id'], []).append(
                {'id': t['id'], 'title': t['title'], 'plays': t['plays'], 'remembered': t['id'] in remembered})
        result = []
        for a in albums:
            songs = by_album.get(a['id'], [])
            result.append({
                'id': a['id'], 'artist': a['artist'], 'title': a['title'], 'year': a['year'],
                'plays': a['plays'], 'first_played': a['first_played'], 'last_played': a['last_played'],
                # ids of removed albums can come back: the version keeps browsers from showing a cached old cover
                'cover': f'api/collection/{a["id"]}/cover?v={int((a["cover_at"] or a["first_played"]) * 1e6)}'
                if a['cover_type'] else None,
                'favorite': songs[0] if songs else None,
                'tracks': songs,
                'track_count': len(songs),
                'remembered': sum(1 for song in songs if song['remembered']),
            })
        return result

    def cover(self, album_id: int) -> tuple[bytes, str] | None:
        with self.lock:
            row = self.db.execute('SELECT cover_type FROM albums WHERE id = ?', (album_id,)).fetchone()
        if not row or not row['cover_type']:
            return None
        try:
            return (self.covers / str(album_id)).read_bytes(), row['cover_type']
        except OSError:
            return None

    def merge(self, source_id: int, target_id: int) -> bool:
        """Put every song of `source` into `target` (counts add up) and drop `source`."""
        if source_id == target_id:
            return False
        with self.lock:
            tracks = self.db.execute('SELECT id FROM tracks WHERE album_id = ?', (source_id,)).fetchall()
            exists = self.db.execute('SELECT 1 FROM albums WHERE id = ?', (target_id,)).fetchone()
        if not exists:
            return False
        for t in tracks:
            self.move_track(t['id'], target_id, drop_empty=False)
        with self.lock, self.db:
            src = self.db.execute('SELECT cover_type FROM albums WHERE id = ?', (source_id,)).fetchone()
            dst = self.db.execute('SELECT cover_type FROM albums WHERE id = ?', (target_id,)).fetchone()
            if src and src['cover_type'] and not dst['cover_type']:
                (self.covers / str(source_id)).replace(self.covers / str(target_id))
                self.db.execute('UPDATE albums SET cover_type = ?, cover_at = ? WHERE id = ?',
                                (src['cover_type'], time.time(), target_id))
            # the services will keep using the merged record's name: file it here from now on
            self.db.execute('UPDATE album_aliases SET album_id = ? WHERE album_id = ?', (target_id, source_id))
            old = self.db.execute('SELECT key FROM albums WHERE id = ?', (source_id,)).fetchone()
            if old:
                self._alias(old['key'], target_id)
        self.remove(source_id)
        return True

    def move_track(self, track_id: int, target_id: int, drop_empty: bool = True) -> bool:
        """Move one song (with its plays) to another album; merges with a song of the same title there."""
        with self.lock, self.db:
            track = self.db.execute('SELECT * FROM tracks WHERE id = ?', (track_id,)).fetchone()
            target = self.db.execute('SELECT id FROM albums WHERE id = ?', (target_id,)).fetchone()
            if not track or not target or track['album_id'] == target_id:
                return False
            source_id = track['album_id']
            twin = self.db.execute('SELECT * FROM tracks WHERE album_id = ? AND key = ?', (target_id, track['key'])).fetchone()
            if twin:
                self.db.execute('UPDATE tracks SET plays = plays + ?, last_played = MAX(last_played, ?) WHERE id = ?',
                                (track['plays'], track['last_played'], twin['id']))
                self.db.execute('UPDATE plays SET track_id = ? WHERE track_id = ?', (twin['id'], track_id))
                self._move_memory(track_id, twin['id'])
                self.db.execute('DELETE FROM tracks WHERE id = ?', (track_id,))
            else:
                self.db.execute('UPDATE tracks SET album_id = ? WHERE id = ?', (target_id, track_id))
            for album_id in (source_id, target_id):
                self.db.execute(
                    'UPDATE albums SET last_played = COALESCE((SELECT MAX(last_played) FROM tracks WHERE album_id = ?), last_played), '
                    'first_played = MIN(first_played, COALESCE((SELECT MIN(p.played_at) FROM plays p JOIN tracks t ON t.id = p.track_id '
                    'WHERE t.album_id = ?), first_played)) WHERE id = ?', (album_id, album_id, album_id))
            empty = not self.db.execute('SELECT 1 FROM tracks WHERE album_id = ?', (source_id,)).fetchone()
        if drop_empty and empty:
            self.remove(source_id)
        return True

    def _move_memory(self, old_id: int, new_id: int):
        """Keep the song memory (memory.py) with the song when two entries become one."""
        try:
            if self.db.execute('SELECT 1 FROM remembered WHERE track_id = ?', (new_id,)).fetchone():
                self.db.execute('DELETE FROM fingerprints WHERE track_id = ?', (old_id,))
                self.db.execute('DELETE FROM remembered WHERE track_id = ?', (old_id,))
            else:
                self.db.execute('UPDATE fingerprints SET track_id = ? WHERE track_id = ?', (new_id, old_id))
                self.db.execute('UPDATE remembered SET track_id = ? WHERE track_id = ?', (new_id, old_id))
        except sqlite3.OperationalError:
            pass   # memory not enabled: no tables

    def unrecord(self, track) -> bool:
        """Take back the last counted play of `track` (it was counted by mistake); a song
        with no plays left is removed, a record with no songs left too."""
        track_id = self.track_id(track)
        if track_id is None:
            return False
        with self.lock, self.db:
            last = self.db.execute('SELECT rowid FROM plays WHERE track_id = ? ORDER BY played_at DESC LIMIT 1',
                                   (track_id,)).fetchone()
            if last:
                self.db.execute('DELETE FROM plays WHERE rowid = ?', (last[0],))
            self.db.execute('UPDATE tracks SET plays = MAX(plays - 1, 0) WHERE id = ?', (track_id,))
            plays = self.db.execute('SELECT plays FROM tracks WHERE id = ?', (track_id,)).fetchone()['plays']
        if plays == 0:
            remembered = False
            try:
                with self.lock:
                    remembered = bool(self.db.execute('SELECT 1 FROM remembered WHERE track_id = ?', (track_id,)).fetchone())
            except sqlite3.OperationalError:
                pass
            if not remembered:          # never throw away what the memory learned
                self.remove_track(track_id)
        return True

    def remove_track(self, track_id: int) -> bool:
        """Delete one song with its plays (and what the song memory learned of it);
        a record left without songs goes too."""
        with self.lock, self.db:
            row = self.db.execute('SELECT album_id FROM tracks WHERE id = ?', (track_id,)).fetchone()
            if not row:
                return False
            self.db.execute('DELETE FROM tracks WHERE id = ?', (track_id,))   # plays, fingerprints: cascade
            album_id = row['album_id']
            empty = not self.db.execute('SELECT 1 FROM tracks WHERE album_id = ?', (album_id,)).fetchone()
            if not empty:
                self.db.execute('UPDATE albums SET last_played = COALESCE((SELECT MAX(last_played) FROM tracks '
                                'WHERE album_id = ?), last_played) WHERE id = ?', (album_id, album_id))
        if empty:
            self.remove(album_id)
        return True

    def remove(self, album_id: int) -> bool:
        with self.lock, self.db:
            deleted = self.db.execute('DELETE FROM albums WHERE id = ?', (album_id,)).rowcount
        (self.covers / str(album_id)).unlink(missing_ok=True)
        return bool(deleted)

    def totals(self) -> dict:
        with self.lock:
            row = self.db.execute('SELECT (SELECT COUNT(*) FROM albums) AS albums, '
                                  '(SELECT COUNT(*) FROM plays) AS plays').fetchone()
        return {'albums': row['albums'], 'plays': row['plays']}
