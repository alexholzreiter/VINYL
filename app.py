"""VINYL: local Icecast dashboard and audio proxy for a streaming turntable."""
from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timezone

import requests
from flask import Flask, Response, abort, jsonify, render_template, stream_with_context

from recognition import RecognitionService, provider_from_env

ICECAST_URL = os.environ.get('VINYL_ICECAST_URL', 'http://127.0.0.1:8000').rstrip('/')
MOUNT = '/' + os.environ.get('VINYL_MOUNT', '/rapi.mp3').lstrip('/')
STATION = os.environ.get('VINYL_STATION', 'VINYL Radio')
SERVICES = ('icecast2', 'darkice')
# Development aid: loop a local MP3 as if it were the live stream (no Pi needed).
DEMO_AUDIO = os.environ.get('VINYL_DEMO_AUDIO')

app = Flask(__name__)

recognizer = RecognitionService(DEMO_AUDIO or ICECAST_URL + MOUNT, provider_from_env(),
                                loop_file=bool(DEMO_AUDIO))
_recognizer_started = False


@app.before_request
def start_recognizer():
    # started lazily so importing the app (tests, WSGI servers) has no side effects
    global _recognizer_started
    if not _recognizer_started:
        _recognizer_started = True
        recognizer.start()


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


@app.get('/')
def home():
    return render_template('index.html', station=STATION, mount=MOUNT)


def demo_source() -> dict:
    started = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return {'listeners': 1, 'listener_peak': 1, 'bitrate': 128, 'server_name': f'{STATION} (Demo)',
            'title': None, 'stream_start': started.strftime('%a, %d %b %Y %H:%M:%S %z')}


def demo_chunks(path: str, bytes_per_second: int = 16000, chunk_size: int = 4096):
    """Loop the file forever, paced roughly at the stream bitrate like a live source."""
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
    return jsonify(
        icecast=services['icecast2'],
        darkice=services['darkice'],
        stream=bool(source),
        listeners=source.get('listeners', 0),
        peak=source.get('listener_peak', 0),
        bitrate=source.get('bitrate', 0),
        station=source.get('server_name') or STATION,
        title=source.get('title') or None,
        mount=MOUNT,
        since=since,
        streamup=stream_uptime,
        sysup=system_uptime(),
        temp=cpu_temperature(),
        ram=memory_percent(),
        recognition=recognizer.snapshot(),
    )


@app.get('/api/cover')
def cover():
    image = recognizer.cover_image()
    if not image:
        abort(404)
    data, content_type = image
    return Response(data, content_type=content_type, headers={'Cache-Control': 'public, max-age=86400'})


@app.get('/audio')
def audio_proxy():
    if DEMO_AUDIO:
        return Response(stream_with_context(demo_chunks(DEMO_AUDIO)), content_type='audio/mpeg',
                        headers={'Cache-Control': 'no-store'})
    try:
        upstream = requests.get(ICECAST_URL + MOUNT, stream=True, timeout=(3, 15))
        upstream.raise_for_status()
    except requests.RequestException:
        return Response('Icecast nicht erreichbar', status=502)

    def chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=16384):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return Response(stream_with_context(chunks()), content_type='audio/mpeg',
                    headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


if __name__ == '__main__':
    app.run(host=os.environ.get('VINYL_HOST', '0.0.0.0'),
            port=int(os.environ.get('VINYL_PORT', '8080')), threaded=True)
