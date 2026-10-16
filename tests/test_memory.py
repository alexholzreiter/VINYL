import numpy as np
import pytest

import memory as mem
import recognition as rec
from history import History


def song(seed, seconds=60):
    """A synthetic 'song': a melody of notes with harmonics and a little percussion."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * mem.RATE), dtype=np.float32)
    t = 0.0
    while t < seconds:
        dur = rng.choice([0.25, 0.5, 0.75])
        f0 = 110 * 2 ** (rng.integers(0, 36) / 12)
        n = np.arange(int(dur * mem.RATE)) / mem.RATE
        note = sum(np.sin(2 * np.pi * f0 * k * n) / k for k in (1, 2, 3, 4))
        note *= np.exp(-3 * n)
        i = int(t * mem.RATE)
        out[i:i + len(note)] += 0.15 * note[:len(out) - i]
        t += dur
    return out


def play_again(pcm, seed=1):
    """Same record, played again: other gain, surface noise, a few clicks."""
    rng = np.random.default_rng(seed)
    noisy = pcm * 0.8 + rng.normal(0, 0.004, len(pcm)).astype(np.float32)
    for i in rng.integers(0, len(pcm) - 10, 20):
        noisy[i:i + 4] += 0.3
    return noisy


@pytest.fixture
def memory(tmp_path):
    history = History(tmp_path)
    return history, mem.SongMemory(history)


def learn(history, memory, title, pcm):
    history.record(rec.Track(title, 'Artist', album='Album'))
    track_id = next(t['id'] for a in history.albums() for t in a['tracks'] if t['title'] == title)
    assert memory.learn(track_id, mem.hashes(pcm), length=len(pcm) / mem.RATE)
    return track_id


def test_recognises_a_snippet_from_the_middle_of_a_song_played_again(memory):
    history, m = memory
    a, b = song(1), song(2)
    id_a = learn(history, m, 'Song A', a)
    learn(history, m, 'Song B', b)
    start = 31 * mem.RATE
    snippet = play_again(a)[start:start + 12 * mem.RATE]
    found = m.match(mem.hashes(snippet), query_seconds=12)
    assert found is not None
    track_id, position, score = found
    assert track_id == id_a
    assert position == pytest.approx(43, abs=0.2)        # the snippet ended 43 s into the song
    assert m.describe(track_id)['title'] == 'Song A'


def test_unknown_music_is_not_matched(memory):
    history, m = memory
    learn(history, m, 'Song A', song(1))
    learn(history, m, 'Song B', song(2))
    assert m.match(mem.hashes(play_again(song(3))[:12 * mem.RATE])) is None


def test_surface_noise_alone_is_not_matched(memory):
    history, m = memory
    learn(history, m, 'Song A', song(1))
    noise = np.random.default_rng(5).normal(0, 0.004, 12 * mem.RATE).astype(np.float32)
    assert m.match(mem.hashes(noise)) is None


def test_a_song_is_learned_once_and_forgotten_with_the_album(memory):
    history, m = memory
    track_id = learn(history, m, 'Song A', song(1))
    assert not m.learn(track_id, mem.hashes(song(1)), length=60)
    assert m.stats()['songs'] == 1
    history.remove(history.albums()[0]['id'])
    assert m.stats() == {'songs': 0, 'fingerprints': 0}


def test_recorder_streams_and_keeps_the_current_song():
    recorder = mem.SegmentRecorder()
    pcm = (song(1, 30) * 32767).astype('<i2').tobytes()
    step = 1600 * 2
    for i in range(0, len(pcm), step):
        recorder.feed(pcm[i:i + step])
    recorder.start(seconds_ago=10)             # a new song began 10 s ago
    prints = recorder.take()
    assert prints and min(t for _, t in prints) >= 0
    assert max(t for _, t in prints) <= 10 * mem.FPS


# ── end to end through the listener ──────────────────────────────────────────

class Paid(rec.Provider):
    name, label = 'audd', 'AudD'

    def __init__(self):
        self.calls = 0

    def identify(self, wav):
        self.calls += 1
        return rec.Track('Song A', 'Artist', album='Album', year='1994', duration=40, offset=13)


def frames_of(pcm):
    data = (np.clip(pcm, -1, 1) * 32767).astype('<i2').tobytes()
    step = rec.FRAME_SAMPLES * 2
    return [data[i:i + step] for i in range(0, len(data), step)]


def run(listener, pcm, t):
    for f in frames_of(pcm):
        listener.on_frame(f, t)
        t += rec.FRAME_SECONDS
    return t


def test_memory_learns_a_recognised_song_and_names_it_next_time(tmp_path, monkeypatch):
    from unittest import mock
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    monkeypatch.setattr(rec, 'find_cover', lambda track, http: None)
    paid = Paid()
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[rec.MemoryProvider(memory), paid],
                                     memory=memory, on_track=history.record)
    silence = np.zeros(3 * mem.RATE, dtype=np.float32)
    a, b = song(1, 40), song(2, 15)
    with mock.patch.object(rec.threading, 'Thread'):
        t = run(listener, silence, 1000.0)
        t = run(listener, a[:15 * mem.RATE], t)
        listener._identify(listener.buffer and b''.join(listener.buffer), elapsed=13, heard_at=t)
        assert listener.track.title == 'Song A' and paid.calls == 1
        t = run(listener, a[15 * mem.RATE:], t)
        t = run(listener, silence, t)            # gap: Song A is over
        t = run(listener, b, t)
    assert memory.stats()['songs'] == 1
    info = listener.snapshot()['recognition']['memory']
    assert info['songs'] == 1 and info['last_learned']['title'] == 'Song A'
    album = history.albums()[0]
    assert album['remembered'] == 1
    assert [t['remembered'] for t in album['tracks'] if t['title'] == 'Song A'] == [True]

    # the record is played again: the memory names the song, the paid service isn't asked
    again = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[rec.MemoryProvider(memory), paid],
                                  memory=memory, on_track=history.record)
    with mock.patch.object(rec.threading, 'Thread'):
        t = run(again, silence, 5000.0)
        t = run(again, play_again(a)[20 * mem.RATE:34 * mem.RATE], t)
        again._identify(b''.join(again.buffer), elapsed=None, heard_at=t)
    assert again.track.title == 'Song A' and again.track.provider == 'Gedächtnis'
    assert again.track.offset == pytest.approx(34, abs=1.0)
    assert paid.calls == 1
    info = again.snapshot()['recognition']['memory']
    assert info['share'] > 0.5 and info['state'] in ('known', 'partial')   # partial: may still fill in the rest


def test_guesses_are_not_learned(tmp_path):
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', memory=memory, on_track=history.record)
    listener.track = rec.Track('Maybe', 'Someone', album='X', provider='AcoustID')
    history.record(listener.track)
    listener.track_heard_at = listener._segment_start = listener._song_origin = 0.0
    listener.recorder.prints = [(h, t) for h, t in mem.hashes(song(1, 30))]
    listener._learn(30.0, validated=False)
    assert memory.stats()['songs'] == 0


def test_snapshot_shows_a_song_being_learned(tmp_path):
    import time
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', memory=memory, on_track=history.record)
    listener.source = 'music'
    listener.track = rec.Track('New', 'Someone', album='X', provider='AudD')
    history.record(listener.track)
    listener.track_heard_at = listener._song_origin = time.monotonic()
    assert listener.snapshot()['recognition']['memory']['state'] == 'learning'
    listener.track.provider = 'AcoustID'           # a guess is never learned
    assert listener.snapshot()['recognition']['memory']['state'] == 'idle'


def test_snapshot_without_memory_has_no_memory_info():
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg')
    assert listener.snapshot()['recognition']['memory'] is None


def test_a_partly_heard_song_is_completed_later(memory):
    history, m = memory
    full = song(3, 90)
    history.record(rec.Track('Ganz Wien', 'Falco', album='Falco 60'))
    track_id = history.track_id(rec.Track('Ganz Wien', 'Falco', album='Falco 60'))
    # first heard from 60 s on only (VINYL started in the middle of the song)
    tail = [(h, t + int(60 * mem.FPS)) for h, t in mem.hashes(full[60 * mem.RATE:])]
    assert m.learn(track_id, tail, length=90) == 'learned'
    assert m.coverage(track_id) == pytest.approx(30 / 90, abs=0.05)
    # the beginning is unknown, so a snippet from there isn't recognised …
    assert m.match(mem.hashes(play_again(full)[5 * mem.RATE:20 * mem.RATE])) is None
    # … until the whole song was heard
    assert m.learn(track_id, mem.hashes(full), length=90) == 'extended'
    assert m.coverage(track_id) > 0.95
    found = m.match(mem.hashes(play_again(full)[5 * mem.RATE:20 * mem.RATE]), query_seconds=15)
    assert found and found[0] == track_id and found[1] == pytest.approx(20, abs=1)
    assert m.learn(track_id, mem.hashes(full), length=90) is None      # nothing new
    assert m.stats()['songs'] == 1


def test_snapshot_shows_a_partly_known_song(tmp_path):
    import time
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', memory=memory, on_track=history.record)
    listener.source = 'music'
    listener.track = rec.Track('Ganz Wien', 'Falco', album='Falco 60', provider='ACRCloud')
    history.record(listener.track)
    track_id = history.track_id(listener.track)
    memory.learn(track_id, [(h, t + int(60 * mem.FPS)) for h, t in mem.hashes(song(3, 30))], length=240)
    listener.track_heard_at = listener._song_origin = time.monotonic()
    info = listener.snapshot()['recognition']['memory']
    assert info['state'] == 'partial' and info['share'] == pytest.approx(0.12, abs=0.02)


def _pcm_bytes(x):
    return (np.clip(x, -1, 1) * 32767).astype('<i2').tobytes()


@pytest.fixture
def following(tmp_path, monkeypatch):
    """A listener following the track list of 'Falco 60', with two songs in its memory."""
    import time
    from tracklist import AlbumPlan, PlanTrack
    monkeypatch.setattr(rec, 'find_cover', lambda track, http: None)
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    songs = {'Jeanny': song(1, 60), 'Maschine brennt': song(2, 60)}
    for title, pcm in songs.items():
        history.record(rec.Track(title, 'Falco', album='Falco 60'))
        memory.learn(history.track_id(rec.Track(title, 'Falco', album='Falco 60')), mem.hashes(pcm), length=60)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[rec.MemoryProvider(memory)], memory=memory,
                                     on_track=history.record, on_retract=history.unrecord)
    plan = AlbumPlan('id', 'Falco 60', 'Falco', '2017', [PlanTrack('Der Kommissar', 60, 'A'),
                                                        PlanTrack('Maschine brennt', 60, 'A'),
                                                        PlanTrack('Jeanny', 60, 'A')])
    now = time.monotonic()
    listener.source = 'music'
    listener.plan, listener.plan_index, listener.plan_start, listener.plan_confirmed = plan, 0, now - 80, True
    listener.track = rec.Track('Der Kommissar', 'Falco', album='Falco 60', provider='Gedächtnis')
    listener._plan_advance(now - 14, now)          # the list says: Maschine brennt
    assert listener.track.title == 'Maschine brennt'
    return listener, history, songs, now


def plays(history, title):
    return next((t['plays'] for a in history.albums() for t in a['tracks'] if t['title'] == title), 0)


def test_memory_corrects_a_track_list_of_another_pressing(following):
    listener, history, songs, now = following
    assert plays(history, 'Maschine brennt') == 2      # played before (when learned), now counted again
    listener._check_plan(_pcm_bytes(play_again(songs['Jeanny'])[:14 * mem.RATE]), elapsed=14, heard_at=now)
    assert listener.track.title == 'Jeanny' and listener.track.provider == 'Gedächtnis'
    assert not listener.plan_confirmed     # another pressing: every song is recognised from now on
    assert plays(history, 'Maschine brennt') == 1 and plays(history, 'Jeanny') == 2
    assert not listener.identifying


def test_memory_confirms_the_track_list(following):
    listener, history, songs, now = following
    listener._check_plan(_pcm_bytes(play_again(songs['Maschine brennt'])[:14 * mem.RATE]), elapsed=14, heard_at=now)
    assert listener.track.title == 'Maschine brennt' and listener.plan_confirmed
    assert plays(history, 'Maschine brennt') == 2


def test_an_unheard_expected_song_sends_the_listener_back_to_the_services(following):
    listener, history, songs, now = following
    listener._check_plan(_pcm_bytes(play_again(song(9, 20))[:14 * mem.RATE]), elapsed=14, heard_at=now)
    assert not listener.plan_confirmed              # the next request goes to a service
    assert plays(history, 'Maschine brennt') == 1
    assert history.track_id(rec.Track('Maschine brennt', 'Falco', album='Falco 60'))   # learned songs stay


def test_export_and_import_carry_songs_and_covers_to_another_vinyl(tmp_path):
    source = History(tmp_path / 'a')
    m = mem.SongMemory(source)
    full = song(4, 60)
    source.record(rec.Track('Jeanny', 'Falco', album='Falco 60', year='2017'), cover=(b'cover', 'image/jpeg'))
    m.learn(source.track_id(rec.Track('Jeanny', 'Falco', album='Falco 60')), mem.hashes(full), length=60)
    data = mem.SongMemory(source).export()
    import json
    data = json.loads(json.dumps(data))          # it travels as a file

    target = History(tmp_path / 'b')
    other = mem.SongMemory(target)
    assert other.import_(data) == {'learned': 1, 'extended': 0, 'skipped': 0}
    [entry] = other.songs()
    assert (entry['title'], entry['album'], entry['complete']) == ('Jeanny', 'Falco 60', True)
    album = target.albums()[0]
    assert target.cover(album['id']) == (b'cover', 'image/jpeg') and album['plays'] == 0   # no play counted
    found = other.match(mem.hashes(play_again(full)[20 * mem.RATE:34 * mem.RATE]), query_seconds=14)
    assert found and found[0] == entry['id']
    assert other.import_(data) == {'learned': 0, 'extended': 0, 'skipped': 1}   # nothing new the second time

    with pytest.raises(ValueError):
        other.import_({'format': 'something else'})
    with pytest.raises(ValueError):
        other.import_(dict(data, fingerprint={'rate': 8000}))


def test_memory_api(tmp_path, monkeypatch):
    import app as vinyl
    from settings import SettingsStore
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    monkeypatch.setattr(vinyl, 'collection', history)
    monkeypatch.setattr(vinyl, 'memory', memory)
    monkeypatch.setattr(vinyl, 'store', SettingsStore(tmp_path / 's.json', env={}))
    monkeypatch.setattr(vinyl, '_listener_started', True)
    vinyl.app.secret_key = vinyl.store.secret_key()
    client = vinyl.app.test_client()
    h = {'X-Vinyl': '1'}
    track_id = learn(history, memory, 'Song A', song(1))
    history.record(rec.Track('Song B', 'Artist', album='Album'))
    listed = client.get('/api/memory').get_json()
    assert listed['songs'][0]['title'] == 'Song A' and listed['songs'] == memory.songs()
    assert [s['title'] for s in listed['unlearned']] == ['Song B']      # in the collection, not in the memory
    assert client.get('/api/memory/export', headers=h).status_code == 401
    assert client.delete(f'/api/memory/{track_id}', headers=h).status_code == 401
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=h)
    exported = client.get('/api/memory/export', headers=h)
    assert exported.status_code == 200 and 'attachment' in exported.headers['Content-Disposition']
    assert client.delete(f'/api/memory/{track_id}', headers=h).status_code == 204
    assert memory.songs() == []
    assert client.post('/api/memory/import', json=exported.get_json(), headers=h).get_json()['learned'] == 1
    assert client.post('/api/memory/import', json={'x': 1}, headers=h).status_code == 400


def test_packing_keeps_every_print():
    prints = np.array(mem.hashes(song(5, 30)), dtype=np.int64)
    import zlib
    back = mem.unpack(zlib.decompress(mem.pack(prints)))
    assert sorted(map(tuple, back.tolist())) == sorted(map(tuple, prints.tolist()))


def test_files_of_the_first_export_format_still_import(tmp_path):
    import base64, zlib
    history = History(tmp_path)
    m = mem.SongMemory(history)
    prints = np.array(mem.hashes(song(6, 30)), dtype='<u4')
    old = {'format': 'vinyl-memory/1', 'fingerprint': mem.FINGERPRINT, 'covers': [],
           'songs': [{'title': 'Old', 'artist': 'A', 'album': 'B', 'length': 30,
                      'prints': base64.b64encode(zlib.compress(prints.tobytes())).decode()}]}
    assert m.import_(old)['learned'] == 1


def learner(tmp_path, duration):
    """A listener that heard a 30 s song from gap to gap, named by a paid service."""
    history = History(tmp_path)
    memory = mem.SongMemory(history)
    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', memory=memory, on_track=history.record)
    listener.track = rec.Track('Song', 'Artist', album='X', provider='AudD', duration=duration)
    history.record(listener.track)
    listener.track_heard_at = listener._segment_start = listener._song_origin = 0.0
    listener._last_loud = 30.0
    listener.recorder.prints = [(h, t) for h, t in mem.hashes(song(1, 30))]
    return listener, memory


def test_a_service_answer_is_learned_when_the_length_matches(tmp_path):
    listener, memory = learner(tmp_path, duration=31)
    listener._learn(32.0, validated=False)
    assert memory.stats()['songs'] == 1


def test_an_unconfirmed_answer_is_not_learned(tmp_path):
    # the service says 3 minutes, the song ran 30 s: maybe the wrong song – wait for a confirmation
    listener, memory = learner(tmp_path, duration=180)
    listener._learn(32.0, validated=False)
    assert memory.stats()['songs'] == 0


def test_a_second_recognition_confirms_the_answer(tmp_path):
    listener, memory = learner(tmp_path, duration=180)
    listener._confirmations = 1
    listener._learn(32.0, validated=False)
    assert memory.stats()['songs'] == 1


def test_a_song_much_longer_than_the_service_said_is_never_learned(tmp_path):
    listener, memory = learner(tmp_path, duration=8)        # 30 s heard, the service said 8 s
    listener._confirmations = 3
    listener._learn(32.0, validated=False)
    assert memory.stats()['songs'] == 0


def test_wrong_song_is_forgotten_and_recognised_again_without_that_service(tmp_path, monkeypatch):
    from unittest import mock
    monkeypatch.setattr(rec, 'find_cover', lambda track, http: None)
    history = History(tmp_path)
    asked = []

    class Service(rec.Provider):
        def __init__(self, name, title):
            self.name, self.label, self.title = name, name, title
        def identify(self, wav):
            asked.append(self.label)
            return rec.Track(self.title, 'Artist', album='X', provider=self.label)

    listener = rec.TurntableListener('x', ffmpeg='ffmpeg', providers=[Service('AudD', 'Wrong'), Service('ACRCloud', 'Right')],
                                     on_track=history.record, on_retract=history.unrecord)
    listener.source = 'music'
    listener.buffer.append(b'\0\0' * 16000)
    listener._identify(b''.join(listener.buffer), elapsed=10)
    assert listener.track.title == 'Wrong'
    wrong_at = listener.track.recognized_at
    assert not listener.reject(recognized_at=wrong_at + 5)        # a newer song: nothing happens
    with mock.patch.object(rec.threading, 'Thread') as thread:
        assert listener.reject(recognized_at=wrong_at)
        target, args = thread.call_args.kwargs['target'], thread.call_args.kwargs['args']
    assert listener.track is None and not [a for a in history.albums() for t in a['tracks'] if t['title'] == 'Wrong']
    target(*args)                                                  # the new recognition
    assert listener.track.title == 'Right' and asked == ['AudD', 'ACRCloud']


def test_reject_endpoint(monkeypatch):
    import app as vinyl
    monkeypatch.setattr(vinyl, '_listener_started', True)
    calls = []
    monkeypatch.setattr(vinyl.listener, 'reject', lambda at=None: calls.append(at) or at == 5.0)
    client = vinyl.app.test_client()
    assert client.post('/api/recognition/reject', json={'recognized_at': 5.0}).status_code == 403   # not from VINYL
    h = {'X-Vinyl': '1'}
    assert client.post('/api/recognition/reject', json={'recognized_at': 5.0}, headers=h).status_code == 204
    assert client.post('/api/recognition/reject', json={'recognized_at': 6.0}, headers=h).status_code == 409
    assert client.post('/api/recognition/reject', json={'recognized_at': 'x'}, headers=h).status_code == 400
    assert calls == [5.0, 6.0]
