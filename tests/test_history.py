import pytest

import app as vinyl
import recognition as rec
from history import History, normalise
from settings import SettingsStore


def song(title, artist='Megadeth', album='Youthanasia', year='1994'):
    return rec.Track(title, artist, album=album, year=year)


@pytest.fixture
def history(tmp_path):
    return History(tmp_path)


def test_songs_are_grouped_into_albums_with_play_counts(history):
    history.record(song('Train Of Consequences'), now=100)
    history.record(song('A Tout Le Monde'), now=200)
    history.record(song('A Tout Le Monde'), now=300)
    history.record(song('So What', 'Miles Davis', 'Kind of Blue', '1959'), now=400)
    albums = history.albums()
    assert [a['title'] for a in albums] == ['Kind of Blue', 'Youthanasia']      # last played first
    youth = albums[1]
    assert youth['plays'] == 3 and youth['track_count'] == 2
    assert youth['favorite'] == {'title': 'A Tout Le Monde', 'plays': 2}
    assert history.totals() == {'albums': 2, 'plays': 4}


def test_remasters_and_spelling_land_on_the_same_record(history):
    history.record(song('Addicted to Chaos', album='Youthanasia (2004 Remaster)'))
    history.record(song('addicted to chaos', artist='MEGADETH', album='youthanasia'))
    albums = history.albums()
    assert len(albums) == 1 and albums[0]['title'] == 'Youthanasia'
    assert albums[0]['favorite']['plays'] == 2
    assert normalise('Kind of Blue [Deluxe Edition]') == 'kind of blue'


def test_songs_without_album_are_singles(history):
    history.record(rec.Track('Race to Libertalia', 'Henry Jackman'))
    assert history.albums()[0]['title'] == 'Race to Libertalia'


def test_cover_is_stored_once_and_survives_reopening(history, tmp_path):
    album_id = history.record(song('A'), cover=(b'jpeg-1', 'image/jpeg'))
    history.record(song('B'), cover=(b'jpeg-2', 'image/jpeg'))
    assert history.cover(album_id) == (b'jpeg-1', 'image/jpeg')
    reopened = History(tmp_path)
    assert reopened.albums()[0]['cover'] == f'api/collection/{album_id}/cover'
    assert reopened.cover(album_id) == (b'jpeg-1', 'image/jpeg')


def test_remove_album(history):
    album_id = history.record(song('A'), cover=(b'x', 'image/png'))
    assert history.remove(album_id)
    assert history.albums() == [] and history.cover(album_id) is None
    assert not history.remove(album_id)


def test_listener_adds_new_songs_but_not_confirmations(history, monkeypatch):
    provider = rec.Provider()
    provider.name = 'p'
    provider.identify = lambda wav: rec.Track('So What', 'Miles Davis', album='Kind of Blue', duration=500)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], on_track=history.record)
    monkeypatch.setattr(rec, 'find_cover', lambda track, http: (b'img', 'image/jpeg'))
    listener._identify(b'', elapsed=14)
    listener._identify(b'', elapsed=200)     # same song confirmed: not a second play
    assert history.totals() == {'albums': 1, 'plays': 1}


def test_collection_api(tmp_path, monkeypatch):
    monkeypatch.setattr(vinyl, 'collection', History(tmp_path))
    monkeypatch.setattr(vinyl, 'store', SettingsStore(tmp_path / 's.json', env={}))
    monkeypatch.setattr(vinyl, '_listener_started', True)
    client = vinyl.app.test_client()
    album_id = vinyl.collection.record(song('A'), cover=(b'img', 'image/jpeg'))
    data = client.get('/api/collection').get_json()
    assert data['totals'] == {'albums': 1, 'plays': 1}
    assert client.get(data['albums'][0]['cover'].join(['/', ''])).data == b'img'
    assert client.get('/api/collection/999/cover').status_code == 404
    assert client.delete(f'/api/collection/{album_id}', headers={'X-Vinyl': '1'}).status_code == 401
