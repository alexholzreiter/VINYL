"""VINYL: local Icecast dashboard and audio proxy for a streaming turntable."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone

import requests
from flask import Flask, Response, abort, jsonify, render_template, request, session, stream_with_context

from history import History
from recognition import USER_AGENT, TurntableListener, build_providers, cover_candidates, download_cover
from tracklist import fetch_plan
from settings import SettingsStore, default_path
import i18n

ICECAST_URL = os.environ.get('VINYL_ICECAST_URL', 'http://127.0.0.1:8000').rstrip('/')
MOUNT = '/' + os.environ.get('VINYL_MOUNT', '/rapi.mp3').lstrip('/')
STATION = os.environ.get('VINYL_STATION', 'VINYL Radio')
SERVICES = ('icecast2', 'darkice')
# Development aid: loop a local MP3 as if it were the live stream (no Pi needed).
DEMO_AUDIO = os.environ.get('VINYL_DEMO_AUDIO')

# show recognition results and cover lookups in `journalctl -u vinyl`
logging.basicConfig(level=logging.INFO, format='%(name)s: %(message)s')
logging.getLogger('werkzeug').setLevel(logging.WARNING)   # no line per status poll

def asset_version() -> str:
    """Changes whenever the frontend files change, so open dashboards can reload themselves."""
    base = os.path.dirname(os.path.abspath(__file__))
    stamp = 0
    for folder in ('static', 'templates'):
        for root, _, files in os.walk(os.path.join(base, folder)):
            stamp = max([stamp, *(os.stat(os.path.join(root, f)).st_mtime_ns for f in files)])
    return format(stamp, 'x')


VERSION = '1.0.0'
ASSET_VERSION = asset_version()
BUILT = datetime.fromtimestamp(int(ASSET_VERSION, 16) / 1e9).strftime('%d.%m.%Y, %H:%M') if ASSET_VERSION != '0' else ''
store = SettingsStore(default_path())
collection = History(default_path().parent)


def song_memory():
    """The song memory needs numpy; without it (or with VINYL_MEMORY=off) VINYL runs without."""
    if os.environ.get('VINYL_MEMORY', '').lower() in ('off', '0', 'false', 'no'):
        return None
    try:
        from memory import SongMemory
    except ImportError:
        logging.getLogger('vinyl').warning('numpy is not installed: song memory disabled')
        return None
    return SongMemory(collection)


memory = song_memory()


def filed_album(track) -> str | None:
    """The record the owner filed this song on (it may differ from the album a service names)."""
    album_id = collection.album_id(track)
    name = collection.album_name(album_id) if album_id else None
    return name[0] if name else track.album


def cover_from_collection(track):
    album_id = collection.album_id(track)
    return collection.cover(album_id) if album_id else None

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024    # memory imports


@app.context_processor
def page_context():
    lang = current_language()
    return {'vinyl_version': VERSION, 'vinyl_built': BUILT, 'lang': lang,
            't': lambda text, **values: i18n.translate(text, lang, **values),
            # the table the scripts need (empty for English, the source language)
            'i18n_table': i18n.TABLES.get(lang, {}) if lang != i18n.DEFAULT else {}}


def current_language() -> str:
    return i18n.pick(request.cookies.get(i18n.COOKIE), request.headers.get('Accept-Language'))


def tr(text: str, **values) -> str:
    """A message for this request's visitor, in their language."""
    return i18n.translate(text, current_language(), **values)
app.secret_key = store.secret_key()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict')

listener = TurntableListener(DEMO_AUDIO or ICECAST_URL + MOUNT, loop_file=bool(DEMO_AUDIO),
                             threshold_db=float(store.get('silence_db')),
                             providers=build_providers(store, memory=memory), on_request=store.count_request,
                             state_dir=default_path().parent, auto_return=bool(store.get('auto_return')),
                             side_end_seconds=float(store.get('side_end_seconds')),
                             on_track=collection.record,
                             plan_fetcher=lambda t: fetch_plan(t.artist, t.title, filed_album(t), requests.Session(), USER_AGENT),
                             memory=memory, cover_lookup=cover_from_collection, on_retract=collection.unrecord)
_listener_started = False


@app.before_request
def start_listener():
    # started lazily so importing the app (tests, WSGI servers) has no side effects
    global _listener_started
    if not _listener_started:
        _listener_started = True
        listener.start()


def service_active(name: str) -> bool:
    """Return True if the systemd unit is active. False on non-systemd hosts."""
    try:
        result = subprocess.run(['systemctl', 'is-active', name],
                                capture_output=True, text=True, timeout=2)
        return result.stdout.strip() == 'active'
    except (OSError, subprocess.SubprocessError):
        return False


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    return f'{days}d {hours}h {rem // 60}m'


def parse_stream_start(value: str, now: datetime | None = None) -> tuple[str, str]:
    """Icecast reports e.g. 'Mon, 13 Oct 2026 14:02:11 +0200'. Returns (since, uptime)."""
    try:
        started = datetime.strptime(value, '%a, %d %b %Y %H:%M:%S %z')
    except (TypeError, ValueError):
        return '—', '—'
    now = now or datetime.now(timezone.utc)
    return started.strftime('%d.%m.%Y %H:%M'), format_duration((now - started).total_seconds())


def memory_percent() -> int | None:
    try:
        with open('/proc/meminfo') as f:
            info = {k: int(v.split()[0]) for k, v in (line.split(':', 1) for line in f)}
        return round(100 * (1 - info['MemAvailable'] / info['MemTotal']))
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        return None


def cpu_temperature() -> float | None:
    try:
        with open('/sys/class/thermal/thermal_zone0/temp') as f:
            return round(int(f.read()) / 1000, 1)
    except (OSError, ValueError):
        return None


def system_uptime() -> str:
    try:
        with open('/proc/uptime') as f:
            return format_duration(float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return '—'


def find_source(stats: dict, mount: str) -> dict:
    """Pick our mountpoint out of Icecast's status-json (single source is a dict, several a list)."""
    sources = stats.get('icestats', {}).get('source', [])
    if isinstance(sources, dict):
        sources = [sources]
    for source in sources:
        if source.get('listenurl', '').split('?')[0].endswith(mount):
            return source
    return {}


def icecast_source() -> dict:
    try:
        r = requests.get(f'{ICECAST_URL}/status-json.xsl', timeout=2)
        r.raise_for_status()
        return find_source(r.json(), MOUNT)
    except (requests.RequestException, ValueError):
        return {}


def station_name(icecast_name: str | None = None) -> str:
    """A name saved in the settings wins, then Icecast's server name, then the default."""
    return store.saved('station') or icecast_name or store.get('station') or STATION


@app.get('/')
def home():
    return render_template('index.html', station=station_name(), mount=MOUNT)


@app.get('/settings')
def settings_page():
    return render_template('settings.html', station=station_name())


def demo_source() -> dict:
    started = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return {'listeners': 1, 'listener_peak': 1, 'bitrate': 128, 'server_name': f'{STATION} (Demo)',
            'title': None, 'stream_start': started.strftime('%a, %d %b %Y %H:%M:%S %z')}


def demo_chunks(path: str, bytes_per_second: int = 20000, chunk_size: int = 4096):
    """Loop the file forever, paced a little above 128 kbps like a live source."""
    interval = chunk_size / bytes_per_second
    while True:
        with open(path, 'rb') as f:
            while chunk := f.read(chunk_size):
                yield chunk
                time.sleep(interval)


@app.get('/api/status')
def status():
    source = demo_source() if DEMO_AUDIO else icecast_source()
    since, stream_uptime = parse_stream_start(source.get('stream_start', ''))
    services = {name: service_active(name) for name in SERVICES}
    system = {'sysup': system_uptime(), 'temp': cpu_temperature(), 'ram': memory_percent()}
    if DEMO_AUDIO:
        # demo mode stands in for a whole Pi, so the dashboard looks complete on a laptop
        services = {name: True for name in SERVICES}
        system = {'sysup': '12d 4h 18m', 'temp': 47.8, 'ram': 31}
    turntable = listener.snapshot()
    track = turntable['recognition'].get('track')
    if track and listener.track:
        # the owner may have filed the song under another record (renamed or merged)
        album_id = collection.album_id(listener.track)
        filed = collection.album_name(album_id) if album_id else None
        if filed:
            track['album'], track['year'] = filed[0], filed[1] or track.get('year')
    return jsonify(
        icecast=services['icecast2'],
        darkice=services['darkice'],
        stream=bool(source),
        listeners=source.get('listeners', 0),
        peak=source.get('listener_peak', 0),
        bitrate=source.get('bitrate', 0),
        station=station_name(source.get('server_name')),
        title=source.get('title') or None,
        mount=MOUNT,
        since=since,
        streamup=stream_uptime,
        **system,
        version=ASSET_VERSION,
        turntable={k: turntable[k] for k in ('source', 'rpm', 'level')},
        recognition={k: v for k, v in turntable['recognition'].items() if k != 'providers'},
    )


@app.get('/api/cover')
def cover():
    image = listener.cover_image()
    if not image:
        abort(404)
    data, content_type = image
    return Response(data, content_type=content_type, headers={'Cache-Control': 'public, max-age=86400'})


# ── record collection ────────────────────────────────────────────────────────

@app.get('/api/collection')
def get_collection():
    current = listener.track
    return jsonify(albums=collection.albums(), totals=collection.totals(),
                   current=collection.album_id(current) if current else None)


@app.get('/api/collection/<int:album_id>/cover')
def collection_cover(album_id: int):
    image = collection.cover(album_id)
    if not image:
        abort(404)
    data, content_type = image
    return Response(data, content_type=content_type, headers={'Cache-Control': 'public, max-age=604800'})


@app.post('/api/collection/<int:album_id>/merge')
def merge_albums(album_id: int):
    require_admin()
    into = (request.get_json(force=True) or {}).get('into')
    return ('', 204) if isinstance(into, int) and collection.merge(album_id, into) else abort(400)


@app.post('/api/collection/tracks/<int:track_id>/move')
def move_track(track_id: int):
    require_admin()
    album = (request.get_json(force=True) or {}).get('album')
    return ('', 204) if isinstance(album, int) and collection.move_track(track_id, album) else abort(400)


@app.patch('/api/collection/<int:album_id>')
def edit_album(album_id: int):
    require_admin()
    data = request.get_json(force=True) or {}
    title, year = data.get('title'), data.get('year')
    if not isinstance(title, (str, type(None))) or not isinstance(year, (str, type(None))):
        abort(400)
    result = collection.update_album(album_id, title=title and title[:200], year=year and year[:10])
    return jsonify(id=result) if result else abort(404)


# the covers last offered per album: the client picks one by number, so the Pi only
# ever downloads URLs it found itself
cover_offers: dict[int, list[dict]] = {}


@app.get('/api/collection/<int:album_id>/covers')
def search_covers(album_id: int):
    require_admin()
    album = next((a for a in collection.albums(limit=1000) if a['id'] == album_id), None)
    if not album:
        abort(404)
    offers = cover_candidates(album['artist'], album['title'], [t['title'] for t in album['tracks']],
                              requests.Session())
    cover_offers[album_id] = offers
    return jsonify(covers=[{k: o[k] for k in ('title', 'url', 'year', 'source', 'songs')} for o in offers])


@app.put('/api/collection/<int:album_id>/cover')
def choose_cover(album_id: int):
    require_admin()
    choice = (request.get_json(force=True) or {}).get('choice')
    offers = cover_offers.get(album_id) or []
    if not isinstance(choice, int) or not 0 <= choice < len(offers):
        abort(400)
    image = download_cover(offers[choice]['url'], requests.Session())
    if not image:
        abort(502)
    if not collection.set_cover(album_id, image):
        abort(404)
    if listener.track and collection.album_id(listener.track) == album_id:
        listener.replace_cover(image)      # the record on the platter: update "Jetzt läuft" and the label too
    return '', 204


@app.post('/api/recognition/reject')
def reject_song():
    """'Wrong song': forget the current recognition and ask again. Open to everyone in the
    home network (the TV app too), but only from VINYL's own pages and apps."""
    if not same_origin():
        abort(403)
    recognized_at = (request.get_json(silent=True) or {}).get('recognized_at')
    if recognized_at is not None and not isinstance(recognized_at, (int, float)):
        abort(400)
    return ('', 204) if listener.reject(recognized_at) else abort(409)


# ── song memory ──────────────────────────────────────────────────────────────

def need_memory():
    if not memory:
        abort(404)


@app.get('/api/memory')
def memory_songs():
    need_memory()
    return jsonify(songs=memory.songs(), unlearned=memory.unlearned(), totals=memory.stats())


@app.delete('/api/memory/<int:track_id>')
def forget_song(track_id: int):
    require_admin()
    need_memory()
    if not memory.forget(track_id):
        abort(404)
    listener.forget_memory_cache()
    return '', 204


@app.get('/api/memory/export')
def export_memory():
    require_admin()
    need_memory()
    name = f'vinyl-memory-{datetime.now():%Y-%m-%d}.json'
    return Response(json.dumps(memory.export(), separators=(',', ':')), content_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})


@app.post('/api/memory/import')
def import_memory():
    require_admin()
    need_memory()
    try:
        result = memory.import_(request.get_json(force=True, silent=True))
    except ValueError as err:
        return jsonify(error=tr(str(err))), 400
    listener.forget_memory_cache()
    return jsonify(result)


@app.delete('/api/collection/tracks/<int:track_id>')
def delete_track(track_id: int):
    require_admin()
    return ('', 204) if collection.remove_track(track_id) else abort(404)


@app.delete('/api/collection/<int:album_id>')
def delete_from_collection(album_id: int):
    require_admin()
    return ('', 204) if collection.remove(album_id) else abort(404)


# ── settings API ─────────────────────────────────────────────────────────────

def same_origin() -> bool:
    """Mutating calls must come from our own page (custom header + matching origin)."""
    if request.headers.get('X-Vinyl') != '1':
        return False
    origin = request.headers.get('Origin')
    return origin is None or origin.split('://', 1)[-1] == request.host


def require_admin():
    if not same_origin():
        abort(403)
    if not session.get('admin'):
        abort(401)


def apply_settings():
    listener.configure(build_providers(store, memory=memory), float(store.get('silence_db')), bool(store.get('auto_return')),
                       float(store.get('side_end_seconds')))


@app.get('/api/settings')
def get_settings():
    state = {'has_password': store.has_password, 'authenticated': bool(session.get('admin'))}
    if not session.get('admin'):
        return jsonify(state)
    snapshot = listener.snapshot()
    return jsonify(**state, settings=store.public(), level=snapshot['level'], source=snapshot['source'],
                   providers=snapshot['recognition']['providers'], fpcalc=bool(shutil.which('fpcalc')),
                   memory=memory.stats() if memory else None)


@app.put('/api/settings')
def put_settings():
    require_admin()
    try:
        store.update(request.get_json(force=True) or {})
    except (ValueError, TypeError) as err:
        return jsonify(error=tr(str(err))), 400
    apply_settings()
    return get_settings()


@app.post('/api/auth/setup')
def auth_setup():
    if not same_origin():
        abort(403)
    if store.has_password:
        return jsonify(error=tr('There already is a password.')), 409
    try:
        store.set_password((request.get_json(force=True) or {}).get('password', ''))
    except ValueError as err:
        return jsonify(error=tr(str(err))), 400
    app.secret_key = store.secret_key()
    session.clear()
    session['admin'] = True
    return get_settings()


@app.post('/api/auth/login')
def auth_login():
    if not same_origin():
        abort(403)
    try:
        ok = store.check_password((request.get_json(force=True) or {}).get('password', ''))
    except PermissionError as err:
        return jsonify(error=tr(str(err))), 429
    if not ok:
        return jsonify(error=tr('Wrong password.')), 401
    session.clear()
    session['admin'] = True
    return get_settings()


@app.post('/api/auth/logout')
def auth_logout():
    if not same_origin():
        abort(403)
    session.clear()
    return jsonify(has_password=store.has_password, authenticated=False)


@app.post('/api/auth/password')
def auth_password():
    require_admin()
    data = request.get_json(force=True) or {}
    if not store.check_password(data.get('current', '')):
        return jsonify(error=tr('The current password is wrong.')), 401
    try:
        store.set_password(data.get('new', ''))
    except ValueError as err:
        return jsonify(error=tr(str(err))), 400
    app.secret_key = store.secret_key()
    session.clear()
    session['admin'] = True
    return get_settings()


@app.get('/audio')
def audio_proxy():
    if DEMO_AUDIO:
        return Response(stream_with_context(demo_chunks(DEMO_AUDIO)), content_type='audio/mpeg',
                        headers={'Cache-Control': 'no-store'})
    try:
        upstream = requests.get(ICECAST_URL + MOUNT, stream=True, timeout=(3, 15))
        upstream.raise_for_status()
    except requests.RequestException:
        return Response('Icecast not reachable', status=502)

    def chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=16384):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return Response(stream_with_context(chunks()), content_type='audio/mpeg',
                    headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@app.get('/api/info')
def info():
    """Who is this? For clients that connect by address (and to check a Bonjour hit)."""
    return jsonify(app='vinyl', version=VERSION, station=station_name(None), audio='audio',
                   memory=bool(memory))


if __name__ == '__main__':
    from discovery import announce
    port = int(os.environ.get('VINYL_PORT', '8080'))
    bonjour = announce('VINYL', port, VERSION, station_name(None))
    app.run(host=os.environ.get('VINYL_HOST', '0.0.0.0'),
            port=port, threaded=True)
