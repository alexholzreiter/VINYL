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
    assert (youth['favorite']['title'], youth['favorite']['plays']) == ('A Tout Le Monde', 2)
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
    assert reopened.albums()[0]['cover'].startswith(f'api/collection/{album_id}/cover?v=')
    assert reopened.cover(album_id) == (b'jpeg-1', 'image/jpeg')


def test_a_reused_album_id_gets_a_new_cover_url(history):
    old = history.record(rec.Track('X', 'Old', album='Gone'), cover=(b'old', 'image/jpeg'), now=1000)
    old_url = history.albums()[0]['cover']
    history.remove(old)
    new = history.record(rec.Track('Y', 'New', album='Here'), cover=(b'new', 'image/jpeg'), now=2000)
    assert new == old                      # SQLite hands out the freed id again …
    assert history.albums()[0]['cover'] != old_url    # … but browsers must not show the cached cover
    assert history.cover(new) == (b'new', 'image/jpeg')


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


def test_co_artists_land_on_the_same_record(history):
    history.record(song('Race to Libertalia', 'Henry Jackman', 'Uncharted 4', '2016'))
    history.record(song("Brother's Keeper", 'Henry Jackman, Greg Edmonson', 'Uncharted 4', '2016'))
    albums = history.albums()
    assert len(albums) == 1 and albums[0]['track_count'] == 2
    assert albums[0]['artist'] == 'Henry Jackman'


def test_existing_duplicates_are_merged_on_open(tmp_path):
    h = History(tmp_path)
    a = h.record(song('A', 'Henry Jackman', 'Uncharted 4'), cover=(b'img', 'image/jpeg'), now=100)
    # simulate an entry written with the old key (full artist string)
    with h.db:
        b = h.db.execute("INSERT INTO albums (key, artist, title, first_played, last_played) "
                         "VALUES ('old', 'Henry Jackman, Greg Edmonson', 'Uncharted 4', 200, 200)").lastrowid
        h.db.execute("INSERT INTO tracks (album_id, key, title, plays, last_played) VALUES (?, 'b', 'B', 1, 200)", (b,))
    reopened = History(tmp_path)
    albums = reopened.albums()
    assert len(albums) == 1 and albums[0]['id'] == a and albums[0]['track_count'] == 2
    assert albums[0]['last_played'] == 200


def test_merge_albums_adds_up_plays(history):
    a = history.record(song('Same Song', album='Album'), cover=(b'a', 'image/jpeg'), now=100)
    history.record(song('Other', album='Album'), now=110)
    b = history.record(song('Third', album='Album (typo)'), now=200)
    history.record(song('Third', album='Album (typo)'), now=300)
    assert history.merge(b, a)
    [album] = history.albums()
    assert album['id'] == a and album['plays'] == 4 and album['last_played'] == 300
    assert album['favorite']['title'] == 'Third' and album['favorite']['plays'] == 2
    assert history.totals() == {'albums': 1, 'plays': 4}
    assert not history.merge(a, a) and not history.merge(a, 999)


def test_move_a_song_to_another_album(history):
    a = history.record(song('Right', album='Countdown'), now=100)
    b = history.record(song('Misfiled', album='Warchest'), cover=(b'w', 'image/jpeg'), now=200)
    track_id = next(t['id'] for al in history.albums() for t in al['tracks'] if t['title'] == 'Misfiled')
    assert history.move_track(track_id, a)
    albums = history.albums()
    assert [al['title'] for al in albums] == ['Countdown']          # empty album removed
    assert history.cover(b) is None
    assert {t['title'] for t in albums[0]['tracks']} == {'Right', 'Misfiled'}


def test_merge_and_move_need_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(vinyl, 'collection', History(tmp_path))
    monkeypatch.setattr(vinyl, 'store', SettingsStore(tmp_path / 's.json', env={}))
    monkeypatch.setattr(vinyl, '_listener_started', True)
    vinyl.app.secret_key = vinyl.store.secret_key()
    client = vinyl.app.test_client()
    h = {'X-Vinyl': '1'}
    a = vinyl.collection.record(song('A', album='One'))
    b = vinyl.collection.record(song('B', album='Two'))
    assert client.post(f'/api/collection/{b}/merge', json={'into': a}, headers=h).status_code == 401
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=h)
    assert client.post(f'/api/collection/{b}/merge', json={'into': a}, headers=h).status_code == 204
    track = vinyl.collection.albums()[0]['tracks'][0]['id']
    c = vinyl.collection.record(song('C', album='Three'))
    assert client.post(f'/api/collection/tracks/{track}/move', json={'album': c}, headers=h).status_code == 204
    assert client.post(f'/api/collection/tracks/{track}/move', json={'album': 'x'}, headers=h).status_code == 400


def test_a_known_song_named_with_another_album_stays_on_its_record(history):
    falco60 = history.record(song('Ganz Wien', album='Falco 60'), now=100)
    # the services name the album the song first appeared on, or a compilation
    assert history.record(song('Ganz Wien', album='Einzelhaft 25th Anniversary Edition'), now=200) == falco60
    assert len(history.albums()) == 1 and history.albums()[0]['plays'] == 2


def test_merged_and_renamed_albums_keep_catching_their_old_names(history):
    einzelhaft = history.record(song('Ganz Wien', album='Einzelhaft'), cover=(b'e', 'image/jpeg'), now=100)
    hits = history.record(song('Der Kommissar', album="100 80's Hits"), now=200)
    assert history.merge(einzelhaft, hits)
    assert history.update_album(hits, title='Falco 60', year='2017') == hits
    # a new song of the record, named with either old album name, lands on the renamed record
    assert history.record(song('Jeanny', album='Einzelhaft'), now=300) == hits
    assert history.record(song('Vienna Calling', album="100 80's Hits"), now=400) == hits
    [album] = history.albums()
    assert album['title'] == 'Falco 60' and album['year'] == '2017' and album['track_count'] == 4
    # removing the record forgets its old names too
    history.remove(hits)
    history.record(song('Jeanny', album='Einzelhaft'), now=500)
    assert [a['title'] for a in history.albums()] == ['Einzelhaft']


def test_renaming_onto_an_existing_album_merges(history):
    a = history.record(song('One', album='Real'), now=100)
    b = history.record(song('Two', album='Wrong'), now=200)
    assert history.update_album(b, title='Real') == a
    [album] = history.albums()
    assert album['track_count'] == 2


def test_a_chosen_cover_replaces_the_old_one_with_a_new_url(history):
    a = history.record(song('One', album='Real'), cover=(b'old', 'image/jpeg'), now=100)
    url = history.albums()[0]['cover']
    assert history.set_cover(a, (b'new', 'image/png'))
    assert history.cover(a) == (b'new', 'image/png') and history.albums()[0]['cover'] != url
    assert not history.set_cover(999, (b'x', 'image/png'))


def test_edit_album_and_choose_a_cover_via_api(tmp_path, monkeypatch):
    monkeypatch.setattr(vinyl, 'collection', History(tmp_path))
    monkeypatch.setattr(vinyl, 'store', SettingsStore(tmp_path / 's.json', env={}))
    monkeypatch.setattr(vinyl, '_listener_started', True)
    vinyl.app.secret_key = vinyl.store.secret_key()
    offers = [{'title': 'Falco 60', 'url': 'https://cdn.example/f60.jpg', 'year': '2017', 'source': 'Deezer', 'songs': 2}]
    monkeypatch.setattr(vinyl, 'cover_candidates', lambda artist, album, songs, http: offers)
    downloaded = []
    monkeypatch.setattr(vinyl, 'download_cover', lambda url, http: downloaded.append(url) or (b'f60', 'image/jpeg'))
    client = vinyl.app.test_client()
    h = {'X-Vinyl': '1'}
    a = vinyl.collection.record(song('Ganz Wien', 'Falco', album='Einzelhaft'))
    assert client.patch(f'/api/collection/{a}', json={'title': 'Falco 60'}, headers=h).status_code == 401
    assert client.get(f'/api/collection/{a}/covers', headers=h).status_code == 401
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=h)

    r = client.patch(f'/api/collection/{a}', json={'title': 'Falco 60', 'year': '2017'}, headers=h)
    assert r.status_code == 200 and r.get_json() == {'id': a}
    assert client.patch(f'/api/collection/{a}', json={'title': 5}, headers=h).status_code == 400
    assert client.patch('/api/collection/999', json={'title': 'x'}, headers=h).status_code == 404

    assert client.put(f'/api/collection/{a}/cover', json={'choice': 0}, headers=h).status_code == 400  # nothing offered yet
    assert client.get(f'/api/collection/{a}/covers', headers=h).get_json()['covers'][0]['title'] == 'Falco 60'
    assert client.put(f'/api/collection/{a}/cover', json={'url': 'http://intranet/'}, headers=h).status_code == 400
    assert client.put(f'/api/collection/{a}/cover', json={'choice': 0}, headers=h).status_code == 204
    assert downloaded == ['https://cdn.example/f60.jpg']      # only URLs the Pi found itself
    assert vinyl.collection.cover(a) == (b'f60', 'image/jpeg')
    [album] = vinyl.collection.albums()
    assert (album['title'], album['year']) == ('Falco 60', '2017')


def test_delete_a_single_song(tmp_path, monkeypatch):
    monkeypatch.setattr(vinyl, 'collection', History(tmp_path))
    monkeypatch.setattr(vinyl, 'store', SettingsStore(tmp_path / 's.json', env={}))
    monkeypatch.setattr(vinyl, '_listener_started', True)
    vinyl.app.secret_key = vinyl.store.secret_key()
    client = vinyl.app.test_client()
    h = {'X-Vinyl': '1'}
    import memory as mem
    memory = mem.SongMemory(vinyl.collection)
    a = vinyl.collection.record(song('Keep', album='Falco 60'), cover=(b'c', 'image/jpeg'))
    vinyl.collection.record(song('Wrong', album='Falco 60'))
    wrong = vinyl.collection.track_id(song('Wrong', album='Falco 60'))
    assert memory.learn(wrong, [(i, i) for i in range(300)], 200)
    assert client.delete(f'/api/collection/tracks/{wrong}', headers=h).status_code == 401
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=h)
    assert client.delete(f'/api/collection/tracks/{wrong}', headers=h).status_code == 204
    [album] = vinyl.collection.albums()
    assert [t['title'] for t in album['tracks']] == ['Keep'] and vinyl.collection.totals()['plays'] == 1
    assert memory.stats() == {'songs': 0, 'fingerprints': 0}      # forgotten too
    assert client.delete(f'/api/collection/tracks/{wrong}', headers=h).status_code == 404
    # the last song takes the record with it
    keep = album['tracks'][0]['id']
    assert client.delete(f'/api/collection/tracks/{keep}', headers=h).status_code == 204
    assert vinyl.collection.albums() == [] and vinyl.collection.cover(a) is None
