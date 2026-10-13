import io
import math
import random
import wave
from array import array
from unittest import mock

import pytest

import recognition as rec
from settings import SettingsStore


def frames(level_db, seconds):
    return [level_db] * round(seconds / rec.FRAME_SECONDS)


def run(detector, levels):
    return [e for e in (detector.feed(l) for l in levels) if e]


# ── level detector ───────────────────────────────────────────────────────────

def test_first_sound_is_a_track_start():
    d = rec.LevelDetector()
    assert run(d, frames(-20, 5)) == ['track_start']


def test_gap_between_songs_starts_a_new_track():
    d = rec.LevelDetector()
    events = run(d, frames(-20, 30) + frames(-58, 2) + frames(-20, 5))
    assert events == ['track_start', 'track_start']


def test_short_dip_is_not_a_gap():
    d = rec.LevelDetector()
    events = run(d, frames(-20, 30) + frames(-58, 0.5) + frames(-20, 5))
    assert events == ['track_start']


def test_crackle_in_the_gap_does_not_trigger_early():
    d = rec.LevelDetector()
    levels = frames(-20, 10) + frames(-58, 2) + [-30] + frames(-58, 1) + frames(-20, 5)
    assert run(d, levels) == ['track_start', 'track_start']


def test_long_silence_means_paused():
    d = rec.LevelDetector()
    assert run(d, frames(-20, 5) + frames(-70, 25)) == ['track_start', 'paused']


# ── scheduler ────────────────────────────────────────────────────────────────

def test_scheduler_waits_for_a_full_snippet_then_targets_song_end():
    s = rec.Scheduler()
    s.track_started(100, snippet_seconds=12)
    assert not s.should_request(105)
    assert s.should_request(113)
    s.requested(113)
    s.result(115, rec.Track('Song', 'Artist', duration=200, offset=20))
    assert s.due == 115 + 180 + s.end_margin


def test_scheduler_backs_off_on_unknown_but_keeps_checking():
    s = rec.Scheduler(retry_delays=(10, 20), recheck=180)
    s.track_started(0)
    s.result(13, None)
    assert s.due == 23
    s.result(23, None)
    assert s.due == 43
    s.result(43, None)
    assert s.due == 223          # songs without gaps in between still get found
    s.result(223, None)
    assert s.due == 403


def test_scheduler_respects_min_interval():
    s = rec.Scheduler(min_interval=30)
    s.requested(100)
    s.track_started(101)
    assert not s.should_request(120)
    assert s.should_request(131)


def test_scheduler_rechecks_without_duration():
    s = rec.Scheduler(recheck=90)
    s.result(10, rec.Track('Song', 'Artist'))
    assert s.due == 100


# ── providers ────────────────────────────────────────────────────────────────

AUDD_HIT = {
    'status': 'success',
    'result': {
        'artist': 'Miles Davis', 'title': 'So What', 'album': 'Kind of Blue',
        'release_date': '1959-08-17', 'timecode': '01:05',
        'apple_music': {'durationInMillis': 562000, 'artwork': {'url': 'https://img/{w}x{h}bb.jpg'}},
    },
}


def test_audd_parse_hit():
    t = rec.AuddProvider.parse(AUDD_HIT)
    assert (t.artist, t.title, t.album, t.year) == ('Miles Davis', 'So What', 'Kind of Blue', '1959')
    assert t.duration == 562 and t.offset == 65
    assert t.cover_url == 'https://img/600x600bb.jpg'


def test_audd_parse_miss_and_error():
    assert rec.AuddProvider.parse({'status': 'success', 'result': None}) is None
    with pytest.raises(rec.ProviderError, match='bad token'):
        rec.AuddProvider.parse({'status': 'error', 'error': {'error_message': 'bad token'}})


def test_acrcloud_parse():
    payload = {'status': {'code': 0}, 'metadata': {'music': [{
        'title': 'Teardrop', 'artists': [{'name': 'Massive Attack'}], 'album': {'name': 'Mezzanine'},
        'release_date': '1998-04-20', 'duration_ms': 330000, 'play_offset_ms': 42000}]}}
    t = rec.AcrCloudProvider.parse(payload)
    assert (t.artist, t.title, t.album, t.year, t.duration, t.offset) == \
        ('Massive Attack', 'Teardrop', 'Mezzanine', '1998', 330, 42)
    assert rec.AcrCloudProvider.parse({'status': {'code': 1001}}) is None


def test_acrcloud_signature_matches_reference_algorithm():
    p = rec.AcrCloudProvider('identify-eu-west-1.acrcloud.com', 'key', 'secret')
    assert p.url == 'https://identify-eu-west-1.acrcloud.com/v1/identify'
    # HMAC-SHA1 over "POST\n/v1/identify\nkey\naudio\n1\n1700000000", base64
    assert p.sign('1700000000') == 'tWbqxXkbyadGeaHIJS/OzfF+KdU='


# ── helpers & service ────────────────────────────────────────────────────────

def test_wav_and_levels():
    tone = array('h', (int(16384 * math.sin(i / 10)) for i in range(rec.FRAME_SAMPLES))).tobytes()
    assert -10 < rec.rms_dbfs(tone) < -8          # half-scale sine ≈ −9 dBFS
    assert rec.rms_dbfs(bytes(rec.FRAME_SAMPLES * 2)) == -120
    with wave.open(io.BytesIO(rec.wav_bytes(tone))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (rec.SAMPLE_RATE, 1, rec.FRAME_SAMPLES)


def test_parse_timecode():
    assert rec.parse_timecode('01:05') == 65
    assert rec.parse_timecode('1:00:01') == 3601
    assert rec.parse_timecode(None) is None
    assert rec.parse_timecode('x') is None


def pcm_frames(seconds, noise=60, clicks_every=None, click=12000, seed=1):
    """Surface noise with optional periodic clicks, as 100 ms frames."""
    rand = random.Random(seed)
    total = int(seconds * rec.SAMPLE_RATE)
    samples = array('h', (int(rand.gauss(0, noise)) for _ in range(total)))
    if clicks_every:
        t = 0.37
        while t < seconds:
            i = int(t * rec.SAMPLE_RATE)
            for k in range(8):
                if i + k < total:
                    samples[i + k] = click if k % 2 == 0 else -click
            t += clicks_every
    data = samples.tobytes()
    step = rec.FRAME_SAMPLES * 2
    return [data[i:i + step] for i in range(0, len(data), step)]


# ── run-out groove ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('period, rpm', [(1.8, 33), (1.83, 33), (60 / 45, 45)])
def test_runout_click_is_detected(period, rpm):
    d = rec.RunoutDetector()
    for f in pcm_frames(13, clicks_every=period):
        d.feed(f)
    assert d.detect() == rpm


def test_plain_surface_noise_is_not_runout():
    d = rec.RunoutDetector()
    for f in pcm_frames(13):
        d.feed(f)
    assert d.detect() is None


def test_random_crackle_is_not_runout():
    d = rec.RunoutDetector()
    rand = random.Random(3)
    frames_ = pcm_frames(13)
    for i, f in enumerate(frames_):
        if rand.random() < 0.06:          # ~8 random pops in 13 s
            b = bytearray(f)
            b[200:216] = array('h', [12000, -12000] * 4).tobytes()
            f = bytes(b)
        d.feed(f)
    assert d.detect() is None


def pops_at(times, seconds=9.5):
    frames_ = pcm_frames(seconds)
    data = bytearray(b''.join(frames_))
    for t in times:
        i = int(t * rec.SAMPLE_RATE) * 2
        data[i:i + 16] = array('h', [12000, -12000] * 4).tobytes()
    step = rec.FRAME_SAMPLES * 2
    return [bytes(data[i:i + step]) for i in range(0, len(data), step)]


def test_two_pops_one_revolution_apart_are_not_runout():
    # pattern measured on a real Pi with the stylus up: a few loud, irregular pops
    d = rec.RunoutDetector()
    for f in pops_at([0.5, 2.3, 5.1, 7.9, 8.37]):
        d.feed(f)
    assert d.detect() is None


def test_dusty_runout_with_extra_crackle_is_detected():
    # periodic click plus a handful of random dust pops in between
    d = rec.RunoutDetector()
    for f in pops_at([0.3, 2.1, 3.9, 5.7, 7.5, 9.3] + [1.0, 1.55, 2.9, 4.6, 6.2, 6.8, 8.1, 8.6]):
        d.feed(f)
    assert d.detect() == 33


def test_runout_tolerates_one_extra_pop():
    d = rec.RunoutDetector()
    for f in pops_at([0.4, 2.2, 4.0, 5.1, 5.8, 7.6, 9.4]):
        d.feed(f)
    assert d.detect() == 33


def test_drum_beats_in_a_quiet_passage_are_not_runout():
    # 133 bpm: every fourth beat is 1.8 s later, but beats in between break the rhythm
    d = rec.RunoutDetector()
    for f in pcm_frames(10, clicks_every=60 / 133.33):
        d.feed(f)
    assert d.detect() is None


def test_runout_needs_a_full_window():
    d = rec.RunoutDetector()
    for f in pcm_frames(5, clicks_every=1.8):
        d.feed(f)
    assert d.detect() is None


# ── provider chain ───────────────────────────────────────────────────────────

class FakeProvider(rec.Provider):
    def __init__(self, name, result=None, error=None, snippet_seconds=12):
        self.name = self.label = name
        self.result, self.error, self.snippet_seconds = result, error, snippet_seconds
        self.calls = []

    def identify(self, wav):
        self.calls.append(len(wav))
        if self.error:
            raise self.error
        return self.result


SONG = rec.Track('So What', 'Miles Davis')


def test_chain_falls_through_on_miss_and_error():
    a = FakeProvider('a', error=rec.ProviderError('quota', fatal=True))
    b = FakeProvider('b', result=None)
    c = FakeProvider('c', result=SONG)
    used = []
    chain = rec.ProviderChain([a, b, c], on_request=used.append, clock=lambda: 1000)
    assert chain.identify(bytes(30 * rec.SAMPLE_RATE * 2)) is SONG
    assert used == ['a', 'b', 'c']
    # the failing provider is on hold for hours, the others stay ready
    assert [p.name for p in chain.ready()] == ['b', 'c']
    assert chain.hold['a'] == 1000 + chain.HOLD_FATAL
    assert chain.status()[0]['error'] == 'quota'


def test_chain_gives_each_provider_its_snippet_length():
    short, long_ = FakeProvider('short', snippet_seconds=12), FakeProvider('long', snippet_seconds=30)
    rec.ProviderChain([short, long_]).identify(bytes(30 * rec.SAMPLE_RATE * 2))
    assert short.calls[0] == 44 + 12 * rec.SAMPLE_RATE * 2
    assert long_.calls[0] == 44 + 30 * rec.SAMPLE_RATE * 2


def test_chain_raises_when_every_provider_fails():
    chain = rec.ProviderChain([FakeProvider('a', error=rec.ProviderError('x')),
                               FakeProvider('b', error=OSError('net'))])
    with pytest.raises(rec.ProviderError):
        chain.identify(b'')


def test_chain_waits_for_the_first_ready_providers_snippet():
    chain = rec.ProviderChain([FakeProvider('acoustid', snippet_seconds=30), FakeProvider('audd')])
    assert chain.snippet_seconds == 30
    chain.hold['acoustid'] = float('inf')
    assert chain.snippet_seconds == 12


def test_audd_errors_are_classified():
    with pytest.raises(rec.ProviderError) as err:
        rec.AuddProvider.parse({'status': 'error', 'error': {'error_code': 901, 'error_message': 'limit'}})
    assert err.value.fatal


# ── AcoustID ─────────────────────────────────────────────────────────────────

ACOUSTID_HIT = {'status': 'ok', 'results': [
    {'score': 0.3, 'recordings': [{'title': 'Wrong'}]},
    {'score': 0.91, 'recordings': [{
        'title': 'Teardrop', 'duration': 330,
        'artists': [{'name': 'Massive Attack', 'joinphrase': ' feat. '}, {'name': 'Elizabeth Fraser'}],
        'releasegroups': [{'title': 'Teardrop (single)', 'type': 'Single'}, {'title': 'Mezzanine', 'type': 'Album'}],
    }]},
]}


def test_acoustid_parse_prefers_best_score_and_album():
    t = rec.AcoustidProvider.parse(ACOUSTID_HIT)
    assert (t.title, t.artist, t.album, t.duration) == \
        ('Teardrop', 'Massive Attack feat. Elizabeth Fraser', 'Mezzanine', 330)


def test_acoustid_parse_low_score_and_bad_key():
    assert rec.AcoustidProvider.parse({'status': 'ok', 'results': [{'score': 0.2, 'recordings': [{'title': 'x'}]}]}) is None
    with pytest.raises(rec.ProviderError) as err:
        rec.AcoustidProvider.parse({'status': 'error', 'error': {'code': 4, 'message': 'invalid API key'}})
    assert err.value.fatal


def test_acoustid_tries_several_song_lengths_until_a_match():
    http = mock.Mock()
    miss = mock.Mock(json=lambda: {'status': 'ok', 'results': []}, raise_for_status=lambda: None)
    hit = mock.Mock(json=lambda: ACOUSTID_HIT, raise_for_status=lambda: None)
    http.post.side_effect = [miss, miss, hit]
    p = rec.AcoustidProvider('key', fpcalc='/bin/true', session=http)
    with mock.patch.object(p, 'fingerprint', return_value='AQAA'), mock.patch.object(rec.time, 'sleep'):
        assert p.identify(b'wav').title == 'Teardrop'
    durations = [c.kwargs['data']['duration'] for c in http.post.call_args_list]
    assert durations == [180, 240, 300]


def test_acoustid_without_fpcalc_is_a_fatal_error():
    p = rec.AcoustidProvider('key', fpcalc=None)
    p.fpcalc = None
    with pytest.raises(rec.ProviderError) as err:
        p.fingerprint(b'')
    assert err.value.fatal


# ── building providers from settings ─────────────────────────────────────────

def test_build_providers_follows_settings_order(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={})
    assert rec.build_providers(store, env={}) == []
    store.update({'audd_token': 'tok', 'acoustid_key': 'k',
                  'providers': [{'id': 'acoustid', 'enabled': True}, {'id': 'audd', 'enabled': True},
                                {'id': 'acrcloud', 'enabled': True}]})
    assert [p.name for p in rec.build_providers(store, env={})] == ['acoustid', 'audd']   # acrcloud incomplete
    assert [p.name for p in rec.build_providers(store, env={'VINYL_RECOGNITION': 'demo'})] == ['demo']


# ── listener ─────────────────────────────────────────────────────────────────

def loud(seconds):
    tone = array('h', (int(8000 * math.sin(i / 7)) for i in range(rec.FRAME_SAMPLES))).tobytes()
    return [tone] * round(seconds / rec.FRAME_SECONDS)


def feed(listener, frames_, t0=0.0):
    t = t0
    for f in frames_:
        listener.on_frame(f, t)
        t += rec.FRAME_SECONDS
    return t


def test_listener_states_music_pause_and_side_end():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', side_end_seconds=28)
    t = feed(listener, loud(3))
    assert listener.source == 'music'
    t = feed(listener, pcm_frames(33, clicks_every=1.8), t)
    assert listener.source == 'side_end' and listener.rpm == 33
    t = feed(listener, loud(3), t)
    assert listener.source == 'music' and listener.rpm is None
    feed(listener, pcm_frames(27), t)
    assert listener.source == 'paused'


def test_listener_never_asks_during_silence():
    provider = FakeProvider('p', result=SONG)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider])
    with mock.patch.object(rec.threading, 'Thread') as thread:
        t = feed(listener, loud(5))               # song starts, but not 13 s yet
        feed(listener, pcm_frames(60), t)         # then a long pause
    thread.assert_not_called()
    assert listener.snapshot()['recognition']['state'] == 'idle'


def test_listener_asks_once_the_snippet_is_complete():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[FakeProvider('p', result=SONG)])
    with mock.patch.object(rec.threading, 'Thread') as thread:
        feed(listener, loud(16))
    assert thread.call_count == 1
    pcm, elapsed, heard_at = thread.call_args.kwargs['args']
    # sent 13 s after the song was confirmed (2 s), with everything heard so far
    assert len(pcm) == 151 * rec.FRAME_SAMPLES * 2
    assert elapsed == pytest.approx(13, abs=0.15)


def test_listener_identify_keeps_cover_for_same_song_and_fills_offset():
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('So What', 'Miles Davis', duration=500)   # fresh result per call
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider])
    with mock.patch.object(rec, 'find_cover', return_value=(b'img', 'image/jpeg')) as cover:
        listener._identify(b'', elapsed=14.0)
        listener._identify(b'', elapsed=200.0)
    assert cover.call_count == 1
    snap = listener.snapshot()['recognition']
    assert snap['track']['title'] == 'So What'
    assert snap['track']['offset'] == 200.0
    assert snap['track']['cover'].startswith('api/cover?v=')


def test_listener_survives_errors_and_reports_them():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg',
                                     providers=[FakeProvider('p', error=rec.ProviderError('quota exceeded'))])
    listener._identify(b'', elapsed=None)
    snap = listener.snapshot()['recognition']
    assert 'Alle' in snap['error']
    assert snap['providers'][0]['error'] == 'quota exceeded'
    assert listener.identifying is False


def test_listener_without_providers_reports_off():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg')
    assert listener.snapshot()['recognition']['state'] == 'off'


# ── cover art ────────────────────────────────────────────────────────────────

def http_stub(routes):
    """Fake requests.Session: routes maps a URL prefix to a JSON payload or (bytes, content type)."""
    def get(url, **kwargs):
        for prefix, payload in routes.items():
            if url.startswith(prefix):
                if isinstance(payload, Exception):
                    raise payload
                if isinstance(payload, tuple):
                    return mock.Mock(content=payload[0], headers={'Content-Type': payload[1]}, raise_for_status=lambda: None)
                return mock.Mock(json=lambda p=payload: p, raise_for_status=lambda: None)
        raise rec.requests.ConnectionError(url)
    return mock.Mock(get=get)


def test_cover_prefers_the_provider_url():
    http = http_stub({'https://img/': (b'jpeg', 'image/jpeg')})
    t = rec.Track('So What', 'Miles Davis', cover_url='https://img/a.jpg')
    assert rec.find_cover(t, http) == (b'jpeg', 'image/jpeg')


def test_cover_falls_back_to_deezer_then_itunes():
    t = rec.Track('Train Of Consequences', 'Megadeth')
    http = http_stub({
        'https://api.deezer.com/search': {'data': []},
        'https://itunes.apple.com/search': {'results': [{'artworkUrl100': 'https://is1/x/100x100bb.jpg'}]},
        'https://is1/x/600x600bb.jpg': (b'itunes', 'image/jpeg'),
    })
    assert rec.find_cover(t, http) == (b'itunes', 'image/jpeg')
    http = http_stub({
        'https://api.deezer.com/search': {'data': [
            {'artist': {'name': 'Some Cover Band'}, 'album': {'cover_xl': 'https://cdn/wrong.jpg'}},
            {'artist': {'name': 'Megadeth'}, 'album': {'cover_xl': 'https://cdn/dz.jpg'}}]},
        'https://cdn/dz.jpg': (b'deezer', 'image/jpeg'),
    })
    assert rec.find_cover(t, http) == (b'deezer', 'image/jpeg')


def test_cover_skips_broken_sources_and_non_images():
    t = rec.Track('Song', 'Artist', album='Album', cover_url='https://bad/x')
    http = http_stub({
        'https://bad/': (b'<html>', 'text/html'),
        'https://api.deezer.com/search': rec.requests.Timeout(),
        'https://itunes.apple.com/search': {'results': []},
        'https://musicbrainz.org/': {'release-groups': [{'id': 'rg1', 'score': 100}]},
        'https://coverartarchive.org/release-group/rg1/': (b'caa', 'image/png'),
    })
    assert rec.find_cover(t, http) == (b'caa', 'image/png')
    assert rec.find_cover(t, http_stub({})) is None


def test_audd_uses_deezer_cover_when_apple_and_spotify_are_missing():
    t = rec.AuddProvider.parse({'status': 'success', 'result': {
        'artist': 'Megadeth', 'title': 'Train Of Consequences',
        'deezer': {'duration': 212, 'album': {'cover_xl': 'https://cdn/dz.jpg'}}}})
    assert t.cover_url == 'https://cdn/dz.jpg' and t.duration == 212


def test_acrcloud_takes_deezer_album_for_the_cover():
    payload = {'status': {'code': 0}, 'metadata': {'music': [{
        'title': 'T', 'artists': [{'name': 'A'}],
        'external_metadata': {'deezer': {'album': {'id': 302127}}}}]}}
    assert rec.AcrCloudProvider.parse(payload).cover_url == 'https://api.deezer.com/album/302127/image?size=xl'


def test_fpcalc_fingerprint_survives_its_end_of_file_warning(tmp_path):
    script = tmp_path / 'fpcalc'
    script.write_text('#!/bin/sh\necho \'{"duration": 30.0, "fingerprint": "AQAA"}\'\n'
                      'echo "ERROR: Error decoding audio frame (End of file)" >&2\nexit 3\n')
    script.chmod(0o755)
    assert rec.AcoustidProvider('key', fpcalc=str(script)).fingerprint(b'wav') == 'AQAA'


def test_last_track_and_cover_survive_a_restart(tmp_path):
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('Addicted to Chaos', 'Megadeth', duration=300)
    first = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], state_dir=tmp_path)
    with mock.patch.object(rec, 'find_cover', return_value=(b'img', 'image/jpeg')):
        first._identify(b'', elapsed=14.0)
    second = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], state_dir=tmp_path)
    assert second.snapshot()['recognition']['track']['title'] == 'Addicted to Chaos'
    assert second.cover_image() == (b'img', 'image/jpeg')


def test_stale_last_track_is_not_restored(tmp_path):
    (tmp_path / 'nowplaying.json').write_text(
        '{"track": {"title": "Old", "artist": "A", "recognized_at": 0}, "cover_type": null}')
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', state_dir=tmp_path)
    assert listener.track is None


def test_auto_return_turns_a_long_silence_into_side_end():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', auto_return=True, min_side_seconds=20)
    t = feed(listener, loud(25))
    t = feed(listener, pcm_frames(100), t)
    assert listener.source == 'paused'                 # 100 s could still be a long quiet passage
    feed(listener, pcm_frames(21), t)
    assert listener.source == 'side_end' and listener.rpm is None


def test_auto_return_short_play_is_still_a_pause():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', auto_return=True, min_side_seconds=20)
    t = feed(listener, loud(8))
    feed(listener, pcm_frames(27), t)
    assert listener.source == 'paused'


def test_music_time_survives_a_pause_and_resets_after_side_end():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', auto_return=True, min_side_seconds=20)
    t = feed(listener, loud(12))
    t = feed(listener, pcm_frames(27), t)        # a pause in the middle of the side
    assert listener.source == 'paused'
    t = feed(listener, loud(12), t)              # 24 s of music on this side now
    t = feed(listener, pcm_frames(121), t)
    assert listener.source == 'side_end'
    t = feed(listener, loud(3), t)               # record turned over
    assert listener.source == 'music' and listener.music_seconds < 5


def test_without_auto_return_a_long_pause_stays_a_pause():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', min_side_seconds=20)
    t = feed(listener, loud(25))
    feed(listener, pcm_frames(27), t)
    assert listener.source == 'paused'


def test_track_stops_being_current_when_a_new_song_starts():
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('Psychotron', 'Megadeth', duration=282)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider])
    with mock.patch.object(rec, 'find_cover', return_value=None):
        listener._identify(b'', elapsed=14.0, heard_at=100.0)
    listener.track_started_at = 90.0
    assert listener.is_current(now=110.0)
    listener.track_started_at = 400.0            # a gap was heard: the next song started
    assert not listener.is_current(now=410.0)
    assert listener.snapshot()['recognition']['track']['current'] is False


def test_track_stops_being_current_after_its_expected_end():
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('Psychotron', 'Megadeth', duration=282, offset=262)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider])
    with mock.patch.object(rec, 'find_cover', return_value=None):
        listener._identify(b'', elapsed=None)
    now = rec.time.monotonic()
    assert listener.is_current(now)
    assert not listener.is_current(now + 20 + 21)   # 20 s left, plus 20 s grace


def test_restored_track_is_shown_as_last_recognised(tmp_path):
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('So What', 'Miles Davis')
    first = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], state_dir=tmp_path)
    with mock.patch.object(rec, 'find_cover', return_value=None):
        first._identify(b'', elapsed=None)
    second = rec.TurntableListener('x', ffmpeg='ffmpeg', state_dir=tmp_path)
    assert second.snapshot()['recognition']['track']['current'] is False


# ── regressions from a quiet soundtrack record (Uncharted 4, 13 Oct) ──────────

def test_quiet_passage_with_soft_pulses_is_neither_pause_nor_side_end():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', auto_return=True, min_side_seconds=20)
    t = feed(listener, loud(30))
    # 20 s below the threshold with timpani-like pulses every 1.8 s
    t = feed(listener, pcm_frames(20, clicks_every=1.8), t)
    assert listener.source == 'music'
    feed(listener, loud(5), t)
    assert listener.source == 'music'


def test_same_title_from_another_service_is_the_same_song(tmp_path):
    from history import History
    history = History(tmp_path)
    answers = iter([rec.Track('The Thieves of Libertalia', 'Henry Jackman', album='Uncharted 4'),
                    rec.Track('The Thieves of Libertalia', 'SCEA', album='Uncharted 4 神秘海域4')])
    provider = FakeProvider('p')
    provider.identify = lambda wav: next(answers)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], on_track=history.record)
    with mock.patch.object(rec, 'find_cover', return_value=None):
        listener._identify(b'', elapsed=14)
        listener._identify(b'', elapsed=64)
    assert listener.track.artist == 'Henry Jackman'
    assert history.totals() == {'albums': 1, 'plays': 1}
    assert rec.same_song(rec.Track('Elysian Fields (Remastered 2004)', 'A'), rec.Track('elysian fields', 'B'))
    assert not rec.same_song(rec.Track('Victory', 'A'), rec.Track('Black Curtains', 'A'))



def test_no_pause_while_a_recognised_song_is_still_running():
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('Race to Libertalia', 'Henry Jackman', duration=300, offset=20)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider], auto_return=True, min_side_seconds=10)
    with mock.patch.object(rec.threading, 'Thread'):
        t = feed(listener, loud(20), t0=rec.time.monotonic())
    with mock.patch.object(rec, 'find_cover', return_value=None):
        listener._identify(b'', elapsed=20, heard_at=t)
    feed(listener, pcm_frames(40), t)                   # a 40 s pianissimo, 4 minutes left in the song
    assert listener.source == 'music'


def test_silence_that_outlasts_the_song_becomes_a_pause():
    provider = FakeProvider('p')
    provider.identify = lambda wav: rec.Track('Race to Libertalia', 'Henry Jackman', duration=80, offset=20)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[provider])
    with mock.patch.object(rec.threading, 'Thread'):
        t = feed(listener, loud(20), t0=rec.time.monotonic())
    with mock.patch.object(rec, 'find_cover', return_value=None):
        listener._identify(b'', elapsed=20, heard_at=t)
    t = feed(listener, pcm_frames(30), t)              # 60 s were left: still "running"
    assert listener.source == 'music'
    listener.track_ends_at = t - 30                    # the song has long ended, silence goes on
    feed(listener, pcm_frames(1), t)
    assert listener.source == 'paused'


def test_run_out_click_alone_is_not_enough_before_two_minutes():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg')
    t = feed(listener, loud(30))
    t = feed(listener, pcm_frames(90, clicks_every=1.8), t)
    assert listener.source == 'paused'
    feed(listener, pcm_frames(40, clicks_every=1.8, seed=2), t)
    assert listener.source == 'side_end' and listener.rpm == 33


def test_cover_candidates_prefer_the_record_with_all_songs():
    class Resp:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    def hit(album_id):
        return {'artist': {'name': 'Falco'}, 'album': {'id': album_id}}

    records = {1: ('Einzelhaft', '1982', ['Ganz Wien', 'Zuviel Hitze']),
               2: ('Falco 60', '2017', ['Der Kommissar', 'Ganz Wien (Remastered)', 'Jeanny']),
               3: ("100 80's Hits", '2009', ['Der Kommissar']),
               4: ('Der Kommissar', '1982', ['Der Kommissar'])}

    class Http:
        def get(self, url, params=None, **kw):
            if '/album/' in url:
                title, year, tracks = records[int(url.rsplit('/', 1)[1])]
                return Resp({'title': title, 'release_date': f'{year}-01-01', 'cover_xl': f'https://dz/{title}.jpg',
                             'tracks': {'data': [{'title': t} for t in tracks]}})
            if url.endswith('/search') and 'Ganz Wien' in params['q']:
                return Resp({'data': [hit(1), hit(1)]})       # the same record twice must count once
            if url.endswith('/search'):
                return Resp({'data': [hit(3), hit(4), hit(2)]})
            if 'itunes' in url:
                return Resp({'results': [{'collectionName': 'Falco 60', 'artistName': 'Falco',
                                          'artworkUrl100': 'https://mz/100x100bb.jpg', 'releaseDate': '2017-02-17'}]})
            return Resp({'data': []})

    offers = rec.cover_candidates('Falco', "100 80's Hits", ['Ganz Wien', 'Der Kommissar'], Http())
    assert offers[0]['title'] == 'Falco 60' and offers[0]['songs'] == 2 and offers[0]['year'] == '2017'
    assert [o['songs'] for o in offers] == [2, 1, 1, 1]
