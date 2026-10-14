from unittest import mock

import recognition as rec
from tracklist import AlbumPlan, PlanTrack, choose_release, parse_release, side_of

from test_recognition import FakeProvider, feed, loud, pcm_frames


RELEASE = {
    'id': 'rel-1', 'title': 'Countdown to Extinction', 'date': '1992-07-14',
    'artist-credit': [{'name': 'Megadeth'}],
    'media': [
        {'position': 1, 'format': '12" Vinyl', 'tracks': [
            {'number': 'A1', 'title': "Skin o' My Teeth", 'length': 194000},
            {'number': 'A2', 'title': 'Symphony of Destruction', 'length': 246000},
            {'number': 'A3', 'title': 'Architecture of Aggression', 'length': 214000}]},
        {'position': 2, 'format': '12" Vinyl', 'tracks': [
            {'number': 'B1', 'title': 'This Was My Life', 'length': 222000},
            {'number': 'B2', 'title': 'Countdown to Extinction', 'length': 249000}]},
    ],
}


def test_parse_release_and_sides():
    plan = parse_release(RELEASE)
    assert plan.album == 'Countdown to Extinction' and plan.year == '1992'
    assert [t.side for t in plan.tracks] == ['A', 'A', 'A', 'B', 'B']
    assert plan.tracks[1].length == 246
    assert plan.locate('SYMPHONY OF DESTRUCTION (Remastered)') == 1
    assert plan.next_on_side(1) == 2
    assert plan.next_on_side(2) is None            # end of side A: the record must be turned over
    assert side_of('7', 2) == '2' and side_of(None, 1) == '1'


def test_choose_release_prefers_same_title_on_vinyl():
    recordings = [{'score': 100, 'releases': [
        {'id': 'cd', 'title': 'Countdown to Extinction', 'status': 'Official', 'media': [{'format': 'CD'}]},
        {'id': 'best-of', 'title': 'Greatest Hits', 'status': 'Official', 'media': [{'format': '12" Vinyl'}]},
        {'id': 'lp', 'title': 'Countdown To Extinction (Remastered)', 'status': 'Official', 'media': [{'format': '12" Vinyl'}]},
    ]}]
    assert choose_release(recordings, 'Countdown to Extinction') == 'lp'
    assert choose_release(recordings, 'Something Else') is None
    pressings = [{'score': 100, 'releases': [
        {'id': 'reissue', 'title': 'Youthanasia', 'status': 'Official', 'date': '2026-01-01', 'media': [{'format': '12" Vinyl'}]},
        {'id': 'original', 'title': 'Youthanasia', 'status': 'Official', 'date': '1994-11-01', 'media': [{'format': '12" Vinyl'}]}]}]
    assert choose_release(pressings, 'Youthanasia') == 'original'


def test_titles_match_without_accents_and_curly_quotes():
    p = AlbumPlan('r', 'Youthanasia', 'Megadeth', '1994',
                  [PlanTrack('À tout le monde', 268, 'A'), PlanTrack('Skin o’ My Teeth', 197, 'A')])
    assert p.locate('A Tout Le Monde') == 0
    assert p.locate("Skin O' My Teeth") == 1


# ── the listener following a side ────────────────────────────────────────────

def plan(*lengths, side='A'):
    return AlbumPlan('r', 'Album', 'Artist', '1992',
                     [PlanTrack(f'Song {i + 1}', length, side) for i, length in enumerate(lengths)])


def following_listener(the_plan, provider=None):
    provider = provider or FakeProvider('p')
    collected = []
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider],
                                     plan_fetcher=lambda track: the_plan,
                                     on_track=lambda track, cover: collected.append(track.title))
    return listener, collected


def recognise_first_song(listener, t, elapsed=15):
    provider = listener.chain.providers[0]
    provider.identify = lambda wav: rec.Track('Song 1', 'Artist', album='Album', duration=60, offset=elapsed)
    with mock.patch.object(rec, 'find_cover', return_value=(b'img', 'image/jpeg')), \
         mock.patch.object(rec.threading, 'Thread', side_effect=lambda target, **kw: mock.Mock(start=target)):
        listener._identify(b'', elapsed=elapsed, heard_at=t)


def test_gap_advances_along_the_list_without_asking_a_service():
    listener, collected = following_listener(plan(60, 50, 40))
    t = feed(listener, loud(15), t0=1000.0)
    recognise_first_song(listener, t)
    assert listener.plan_confirmed and listener.plan_index == 0
    calls = []
    listener.chain.providers[0].identify = lambda wav: calls.append(1)
    with mock.patch.object(rec.threading, 'Thread') as thread:
        t = feed(listener, loud(45), t)          # rest of song 1 (60 s)
        t = feed(listener, pcm_frames(3), t)     # the gap between songs
        t = feed(listener, loud(20), t)
    thread.assert_not_called()                   # no paid request
    assert listener.track.title == 'Song 2' and listener.track.provider == 'Titelliste'
    assert listener.is_current(t)
    assert collected == ['Song 1', 'Song 2']
    assert listener.cover == (b'img', 'image/jpeg')


def test_songs_without_gap_advance_by_length():
    listener, _ = following_listener(plan(60, 50))
    t = feed(listener, loud(15), t0=1000.0)
    recognise_first_song(listener, t)
    with mock.patch.object(rec.threading, 'Thread') as thread:
        t = feed(listener, loud(52), t)          # 60 s listed, songs run into each other
    thread.assert_not_called()
    assert listener.track.title == 'Song 2'


def test_quiet_moment_inside_a_song_is_not_a_new_song():
    listener, _ = following_listener(plan(200, 50))
    t = feed(listener, loud(15), t0=1000.0)
    recognise_first_song(listener, t)
    with mock.patch.object(rec.threading, 'Thread') as thread:
        t = feed(listener, loud(40), t)
        t = feed(listener, pcm_frames(3), t)     # pianissimo at 1:00 of a 3:20 song
        t = feed(listener, loud(20), t)
    thread.assert_not_called()
    assert listener.track.title == 'Song 1' and listener.is_current(t)


def test_length_mismatch_hands_back_to_the_services():
    listener, _ = following_listener(plan(60, 50))
    t = feed(listener, loud(15), t0=1000.0)
    recognise_first_song(listener, t)
    with mock.patch.object(rec.threading, 'Thread'):
        t = feed(listener, loud(10), t)
    listener.plan_start -= 200                   # pretend this song has run far longer than listed
    listener._plan_gap(t)
    assert not listener.plan_confirmed


def test_end_of_side_and_pause_require_a_service_again():
    listener, _ = following_listener(plan(60, 50))
    t = feed(listener, loud(15), t0=1000.0)
    recognise_first_song(listener, t)
    listener.plan_index = 1                      # last song of the side
    with mock.patch.object(rec.threading, 'Thread'):
        listener._plan_advance(t, t)
    assert not listener.plan_confirmed           # music beyond the list: ask a service
    listener.plan_confirmed = True
    listener.detector.paused = False
    with mock.patch.object(rec.threading, 'Thread'):
        feed(listener, pcm_frames(60), t)        # turntable paused / record turned over
    assert listener.source == 'paused' and not listener.plan_confirmed


def test_a_single_is_not_followed(monkeypatch):
    import tracklist
    monkeypatch.setattr(tracklist.time, 'sleep', lambda s: None)
    single = {'id': 'single', 'title': 'The Sound of Musik', 'artist-credit': [{'name': 'Falco'}],
              'media': [{'position': 1, 'format': '7" Vinyl', 'tracks': [
                  {'number': 'A', 'title': 'The Sound of Musik', 'length': 230000},
                  {'number': 'B', 'title': "The Sound of Musik (Rock'n'Soul edit)", 'length': 275000}]}]}
    search = {'recordings': [{'score': 100, 'releases': [{'id': 'single', 'title': 'The Sound of Musik',
                                                          'status': 'Official', 'media': [{'format': '7" Vinyl'}]}]}]}

    class Http:
        def get(self, url, **kw):
            data = search if url.endswith('/recording') else single
            return mock.Mock(json=lambda: data, raise_for_status=lambda: None)

    assert tracklist.fetch_plan('Falco', 'The Sound of Musik', 'The Sound of Musik', Http(), 'test') is None
    assert tracklist.fetch_plan('Megadeth', "Skin o' My Teeth", 'Countdown to Extinction',
                                type('H', (), {'get': lambda self, url, **kw: mock.Mock(
                                    json=lambda: {'recordings': [{'score': 100, 'releases': [
                                        {'id': 'rel-1', 'title': 'Countdown to Extinction', 'media': []}]}]}
                                    if url.endswith('/recording') else RELEASE,
                                    raise_for_status=lambda: None)})(), 'test') is not None
