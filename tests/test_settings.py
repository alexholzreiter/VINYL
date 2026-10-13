import json
import os
import stat

import pytest

import app as vinyl
from settings import SettingsStore, mask

H = {'X-Vinyl': '1'}


# ── store ────────────────────────────────────────────────────────────────────

def test_env_is_the_default_and_saved_values_win(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={'VINYL_AUDD_TOKEN': 'from-env', 'VINYL_SILENCE_DB': '-40'})
    assert store.get('audd_token') == 'from-env'
    assert store.get('silence_db') == -40.0
    store.update({'audd_token': 'saved-token-1234', 'silence_db': -44})
    assert store.get('audd_token') == 'saved-token-1234'
    assert store.get('silence_db') == -44.0


def test_secrets_are_masked_and_deletable(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={})
    store.update({'audd_token': 'abcdefgh1234'})
    public = store.public()
    assert public['secrets']['audd_token'] == '••••1234'
    assert 'abcdefgh1234' not in json.dumps(public)
    store.update({'audd_token': ''})
    assert store.get('audd_token') is None
    assert mask('short') == '••••'


def test_file_is_private_and_survives_reload(tmp_path):
    path = tmp_path / 'data' / 's.json'
    SettingsStore(path, env={}).update({'station': 'Wohnzimmer', 'silence_db': -200})
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    again = SettingsStore(path, env={})
    assert again.get('station') == 'Wohnzimmer'
    assert again.get('silence_db') == -80.0          # clamped


def test_provider_order_is_validated(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={})
    store.update({'providers': [{'id': 'acoustid', 'enabled': True}, {'id': 'bogus', 'enabled': True}]})
    assert [p['id'] for p in store.providers()] == ['acoustid', 'audd', 'acrcloud']
    with pytest.raises(ValueError):
        store.update({'providers': [{'id': 'audd'}, {'id': 'audd'}]})


def test_usage_counts_per_month(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={})
    store.count_request('audd')
    store.count_request('audd')
    assert store.usage() == {'audd': 2}


def test_broken_file_is_kept_aside(tmp_path):
    path = tmp_path / 's.json'
    path.write_text('{not json')
    store = SettingsStore(path, env={})
    assert store.get('station') == 'VINYL Radio'
    assert any(p.name.startswith('s.broken-') for p in tmp_path.iterdir())


# ── API ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / 's.json', env={})
    monkeypatch.setattr(vinyl, 'store', store)
    monkeypatch.setattr(vinyl, '_listener_started', True)    # no ffmpeg in tests
    vinyl.app.secret_key = store.secret_key()
    vinyl.app.config['TESTING'] = True
    return vinyl.app.test_client()


def test_settings_are_hidden_until_logged_in(client):
    data = client.get('/api/settings').get_json()
    assert data == {'has_password': False, 'authenticated': False}


def test_setup_login_and_logout(client):
    assert client.post('/api/auth/setup', json={'password': '123'}, headers=H).status_code == 400
    r = client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=H)
    assert r.status_code == 200 and r.get_json()['authenticated']
    assert client.post('/api/auth/setup', json={'password': 'other-pass'}, headers=H).status_code == 409
    client.post('/api/auth/logout', headers=H)
    assert client.get('/api/settings').get_json()['authenticated'] is False
    assert client.post('/api/auth/login', json={'password': 'wrong-pass'}, headers=H).status_code == 401
    assert client.post('/api/auth/login', json={'password': 'plattenteller'}, headers=H).status_code == 200


def test_saving_requires_login_and_our_header(client):
    assert client.put('/api/settings', json={'station': 'x'}).status_code == 403
    assert client.put('/api/settings', json={'station': 'x'}, headers=H).status_code == 401
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=H)
    cross_site = {**H, 'Origin': 'http://evil.example'}
    assert client.put('/api/settings', json={'station': 'x'}, headers=cross_site).status_code == 403


def test_saved_keys_never_come_back_in_plain_text(client):
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=H)
    r = client.put('/api/settings', headers=H, json={
        'audd_token': 'secret-token-9876', 'station': 'Wohnzimmer',
        'providers': [{'id': 'audd', 'enabled': True}]})
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'secret-token-9876' not in body
    assert r.get_json()['settings']['secrets']['audd_token'] == '••••9876'
    assert [p.name for p in vinyl.listener.chain.providers][-1] == 'audd'      # applied without restart
    assert client.get('/api/status').get_json()['station'] == 'Wohnzimmer'


def test_login_is_rate_limited(client):
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=H)
    for _ in range(5):
        client.post('/api/auth/login', json={'password': 'nope-nope'}, headers=H)
    r = client.post('/api/auth/login', json={'password': 'plattenteller'}, headers=H)
    assert r.status_code == 429


def test_change_password(client):
    client.post('/api/auth/setup', json={'password': 'plattenteller'}, headers=H)
    bad = client.post('/api/auth/password', json={'current': 'x', 'new': 'neues-passwort'}, headers=H)
    assert bad.status_code == 401
    ok = client.post('/api/auth/password', json={'current': 'plattenteller', 'new': 'neues-passwort'}, headers=H)
    assert ok.status_code == 200
    client.post('/api/auth/logout', headers=H)
    assert client.post('/api/auth/login', json={'password': 'neues-passwort'}, headers=H).status_code == 200


def test_settings_page_renders(client):
    assert client.get('/settings').status_code == 200


def test_auto_return_flag(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={'VINYL_AUTO_RETURN': 'yes'})
    assert store.get('auto_return') is True
    store.update({'auto_return': False})
    assert store.get('auto_return') is False
    store.update({'auto_return': 'true'})        # only real booleans switch it on
    assert store.get('auto_return') is False
    store.update({'auto_return': True})
    assert store.public()['auto_return'] is True


def test_edits_from_another_process_are_not_overwritten(tmp_path):
    path = tmp_path / 's.json'
    running = SettingsStore(path, env={})          # the service
    running.count_request('audd')
    script = SettingsStore(path, env={})           # a script editing the file meanwhile
    script.update({'auto_return': True})
    running.count_request('audd')                  # the service saves again
    assert SettingsStore(path, env={}).get('auto_return') is True
    assert running.get('auto_return') is True
    assert running.usage() == {'audd': 2}


def test_side_end_seconds_is_clamped(tmp_path):
    store = SettingsStore(tmp_path / 's.json', env={})
    assert store.get('side_end_seconds') == 120
    store.update({'side_end_seconds': 10})
    assert store.get('side_end_seconds') == 60
    store.update({'side_end_seconds': '300'})
    assert store.get('side_end_seconds') == 300
