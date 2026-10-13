import math
import wave
import io
from array import array
from unittest import mock

import recognition as rec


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


def test_long_silence_means_stopped():
    d = rec.LevelDetector()
    assert run(d, frames(-20, 5) + frames(-70, 25)) == ['track_start', 'stopped']


# ── scheduler ────────────────────────────────────────────────────────────────

def test_scheduler_waits_for_a_full_snippet_then_targets_song_end():
    s = rec.Scheduler()
    s.track_started(100)
    assert not s.should_request(105)
    assert s.should_request(100 + rec.SNIPPET_SECONDS + 1)
    s.requested(113)
    s.result(115, rec.Track('Song', 'Artist', duration=200, offset=20))
    assert s.due == 115 + 180 + s.end_margin


def test_scheduler_backs_off_on_unknown_and_gives_up():
    s = rec.Scheduler(retry_delays=(10, 20))
    s.track_started(0)
    s.result(13, None)
    assert s.due == 23
    s.result(23, None)
    assert s.due == 43
    s.result(43, None)
    assert s.due is None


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
    try:
        rec.AuddProvider.parse({'status': 'error', 'error': {'error_message': 'bad token'}})
    except RuntimeError as err:
        assert 'bad token' in str(err)
    else:
        raise AssertionError('expected RuntimeError')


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


def test_provider_from_env():
    assert rec.provider_from_env({}) is None
    assert isinstance(rec.provider_from_env({'VINYL_AUDD_TOKEN': 't'}), rec.AuddProvider)
    assert isinstance(rec.provider_from_env({'VINYL_RECOGNITION': 'demo'}), rec.DemoProvider)
    assert rec.provider_from_env({'VINYL_RECOGNITION': 'acrcloud', 'VINYL_ACRCLOUD_KEY': 'k'}) is None
    assert rec.provider_from_env({'VINYL_RECOGNITION': 'off', 'VINYL_AUDD_TOKEN': 't'}) is None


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


def test_service_identifies_and_keeps_cover_for_same_song():
    provider = mock.Mock(spec=rec.Provider)
    provider.name = 'fake'
    provider.identify.return_value = rec.Track('So What', 'Miles Davis', album='Kind of Blue', duration=500, offset=20)
    service = rec.RecognitionService('http://x', provider)
    with mock.patch.object(rec, 'find_cover', return_value=(b'img', 'image/jpeg')) as cover:
        service._identify(b'wav')
        service._identify(b'wav')
    assert cover.call_count == 1
    snap = service.snapshot()
    assert snap['track']['title'] == 'So What'
    assert snap['track']['cover'].startswith('api/cover?v=')
    assert service.cover_image() == (b'img', 'image/jpeg')


def test_service_survives_provider_errors():
    provider = mock.Mock(spec=rec.Provider)
    provider.name = 'fake'
    provider.identify.side_effect = RuntimeError('quota exceeded')
    service = rec.RecognitionService('http://x', provider)
    service._identify(b'wav')
    snap = service.snapshot()
    assert snap['state'] == 'listening'
    assert 'quota' in snap['error']
    assert service.busy is False


def test_disabled_service_reports_off():
    service = rec.RecognitionService('http://x', None)
    service.start()
    assert service.snapshot() == {'state': 'off', 'provider': None, 'track': None, 'error': None}
