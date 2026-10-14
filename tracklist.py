"""Following a record side by its track list, so the paid services are asked once per side.

After a song has been recognised, MusicBrainz (free) provides the record's track
list with song lengths, preferably from a vinyl release so sides and order match.
The listener then advances along the list at each song change and only asks a
recognition service again when something doesn't add up.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass

import requests

log = logging.getLogger('vinyl.tracklist')

MB = 'https://musicbrainz.org/ws/2'
_BRACKETS = re.compile(r'\s*[\(\[][^)\]]*[\)\]]')


def norm(text: str | None) -> str:
    """Comparable form of a title: no editions in brackets, accents, punctuation or case
    ("À tout le monde" on MusicBrainz is "A Tout Le Monde" at the services)."""
    plain = unicodedata.normalize('NFKD', _BRACKETS.sub('', text or ''))
    plain = ''.join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r'[^\w]+', ' ', plain.casefold()).strip()


@dataclass
class PlanTrack:
    title: str
    length: float | None   # seconds
    side: str               # "A", "B", … (or the medium number for CD-style numbering)


@dataclass
class AlbumPlan:
    release_id: str
    album: str
    artist: str
    year: str | None
    tracks: list[PlanTrack]

    def locate(self, title: str) -> int | None:
        wanted = norm(title)
        return next((i for i, t in enumerate(self.tracks) if norm(t.title) == wanted), None)

    def next_on_side(self, index: int) -> int | None:
        """The following song on the same side, or None at the end of the side."""
        nxt = index + 1
        if nxt < len(self.tracks) and self.tracks[nxt].side == self.tracks[index].side:
            return nxt
        return None


def side_of(number: str | None, medium: int) -> str:
    match = re.match(r'([A-Za-z]+)', number or '')
    return match.group(1).upper() if match else str(medium)


def parse_release(data: dict) -> AlbumPlan:
    tracks = []
    for medium in data.get('media', []):
        for t in medium.get('tracks', []):
            length = t.get('length') or (t.get('recording') or {}).get('length')
            tracks.append(PlanTrack(title=t.get('title', ''), length=length / 1000 if length else None,
                                    side=side_of(t.get('number'), medium.get('position', 1))))
    credit = data.get('artist-credit') or [{}]
    artist = ''.join(c.get('name', '') + c.get('joinphrase', '') for c in credit) or '?'
    return AlbumPlan(release_id=data.get('id', ''), album=data.get('title', ''), artist=artist,
                     year=(data.get('date') or '')[:4] or None, tracks=tracks)


def choose_release(recordings: list[dict], album: str) -> str | None:
    """Among the releases containing the song, prefer the same album title on vinyl."""
    wanted = norm(album)
    candidates = []
    for rec in recordings:
        for rel in rec.get('releases', []):
            if norm(rel.get('title')) != wanted:
                continue
            formats = ' '.join(m.get('format') or '' for m in rel.get('media', []))
            score = (4 if 'vinyl' in formats.casefold() else 0) + (2 if rel.get('status') == 'Official' else 0) \
                + (1 if rec.get('score', 0) >= 90 else 0)
            # among equals the oldest: usually the original pressing with real A/B sides
            candidates.append((-score, rel.get('date') or '9999', rel.get('id')))
    return min(candidates)[2] if candidates else None


def fetch_plan(artist: str, title: str, album: str, http: requests.Session, user_agent: str) -> AlbumPlan | None:
    """Two MusicBrainz requests: find the release, then its track list."""
    if not album:
        return None
    headers = {'User-Agent': user_agent}
    query = f'recording:"{title}" AND artist:"{artist}" AND release:"{album}"'
    try:
        r = http.get(f'{MB}/recording', params={'query': query, 'fmt': 'json', 'limit': 15},
                     headers=headers, timeout=10)
        r.raise_for_status()
        release_id = choose_release(r.json().get('recordings', []), album)
        if not release_id:
            log.info('No track list found for %s – %s', artist, album)
            return None
        time.sleep(1.1)        # MusicBrainz allows one request per second
        r = http.get(f'{MB}/release/{release_id}', params={'inc': 'recordings+artist-credits', 'fmt': 'json'},
                     headers=headers, timeout=10)
        r.raise_for_status()
        plan = parse_release(r.json())
    except (requests.RequestException, ValueError, KeyError) as err:
        log.info('Track list lookup failed: %s', err)
        return None
    if plan.locate(title) is None or not plan.tracks:
        return None
    if len(plan.tracks) < 4:
        log.info('%s – %s is a single (%d songs): not following it', plan.artist, plan.album, len(plan.tracks))
        return None
    log.info('Following the track list of %s – %s (%d songs, sides %s)', plan.artist, plan.album,
             len(plan.tracks), ''.join(dict.fromkeys(t.side for t in plan.tracks)))
    return plan
