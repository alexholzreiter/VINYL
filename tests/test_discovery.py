import discovery


def test_txt_record_tells_clients_where_things_are():
    props = discovery.service_properties('0.9.0', 'VINYL Radio')
    assert props == {'version': '0.9.0', 'station': 'VINYL Radio', 'path': '/', 'audio': '/audio',
                     'status': '/api/status'}


def test_announcement_can_be_switched_off(monkeypatch):
    monkeypatch.setenv('VINYL_BONJOUR', 'off')
    assert discovery.announce('VINYL', 8080, '0.9.0', 'x') is None


def test_info_endpoint(tmp_path, monkeypatch):
    import app as vinyl
    monkeypatch.setattr(vinyl, '_listener_started', True)
    data = vinyl.app.test_client().get('/api/info').get_json()
    assert data['app'] == 'vinyl' and data['version'] == vinyl.VERSION and data['audio'] == 'audio'
