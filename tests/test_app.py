from datetime import datetime, timezone
from unittest import mock

import pytest
import requests

import app as vinyl


@pytest.fixture
def client():
    vinyl.app.config['TESTING'] = True
    return vinyl.app.test_client()


def test_format_duration():
    assert vinyl.format_duration(0) == '0d 0h 0m'
    assert vinyl.format_duration(90061) == '1d 1h 1m'
    assert vinyl.format_duration(-5) == '0d 0h 0m'


def test_parse_stream_start():
    now = datetime(2026, 10, 13, 14, 0, tzinfo=timezone.utc)
    since, up = vinyl.parse_stream_start('Mon, 12 Oct 2026 12:30:00 +0000', now)
    assert since == '12.10.2026 12:30'
    assert up == '1d 1h 30m'
    assert vinyl.parse_stream_start('garbage') == ('—', '—')
    assert vinyl.parse_stream_start(None) == ('—', '—')


def test_find_source_single_and_list():
    one = {'icestats': {'source': {'listenurl': 'http://pi:8000/rapi.mp3', 'listeners': 2}}}
    assert vinyl.find_source(one, '/rapi.mp3')['listeners'] == 2
    many = {'icestats': {'source': [{'listenurl': 'http://pi:8000/other.ogg'},
                                    {'listenurl': 'http://pi:8000/rapi.mp3?x=1', 'listeners': 5}]}}
    assert vinyl.find_source(many, '/rapi.mp3')['listeners'] == 5
    assert vinyl.find_source({}, '/rapi.mp3') == {}


def test_status_when_icecast_down(client):
    with mock.patch.object(vinyl.requests, 'get', side_effect=requests.ConnectionError), \
         mock.patch.object(vinyl, 'service_active', return_value=False):
        data = client.get('/api/status').get_json()
    assert data['stream'] is False
    assert data['listeners'] == 0
    assert data['station'] == vinyl.STATION
    assert data['title'] is None


def test_status_with_live_source(client):
    stats = {'icestats': {'source': {'listenurl': 'http://pi:8000' + vinyl.MOUNT, 'listeners': 3,
                                     'listener_peak': 7, 'bitrate': 128, 'server_name': 'Wohnzimmer',
                                     'title': 'Side A'}}}
    response = mock.Mock(json=lambda: stats, raise_for_status=lambda: None)
    with mock.patch.object(vinyl.requests, 'get', return_value=response), \
         mock.patch.object(vinyl, 'service_active', return_value=True):
        data = client.get('/api/status').get_json()
    assert data['stream'] and data['icecast'] and data['darkice']
    assert (data['listeners'], data['peak'], data['bitrate']) == (3, 7, 128)
    assert data['station'] == 'Wohnzimmer'
    assert data['title'] == 'Side A'


def test_audio_proxy_unreachable(client):
    with mock.patch.object(vinyl.requests, 'get', side_effect=requests.ConnectionError):
        r = client.get('/audio')
    assert r.status_code == 502


def test_audio_proxy_streams_chunks(client):
    upstream = mock.Mock(raise_for_status=lambda: None)
    upstream.iter_content.return_value = [b'ID3', b'', b'\xff\xfb']
    with mock.patch.object(vinyl.requests, 'get', return_value=upstream):
        r = client.get('/audio')
        body = r.get_data()
    assert r.status_code == 200
    assert r.mimetype == 'audio/mpeg'
    assert body == b'ID3\xff\xfb'
    upstream.close.assert_called_once()


def test_index_renders(client):
    r = client.get('/')
    assert r.status_code == 200
    assert b'importmap' in r.data


def test_demo_mode_reports_live_stream(client):
    with mock.patch.object(vinyl, 'DEMO_AUDIO', '/tmp/demo.mp3'), \
         mock.patch.object(vinyl, 'service_active', return_value=False):
        data = client.get('/api/status').get_json()
    assert data['stream'] is True
    assert data['bitrate'] == 128
    assert data['station'].endswith('(Demo)')
