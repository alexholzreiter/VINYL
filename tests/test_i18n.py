"""English is the source language; German comes from translations/de.json."""
import json
import re
from pathlib import Path

import i18n

ROOT = Path(__file__).resolve().parent.parent


def test_language_from_cookie_then_browser():
    assert i18n.pick('de', 'en-US,en;q=0.9') == 'de'
    assert i18n.pick(None, 'de-AT,de;q=0.9,en;q=0.8') == 'de'
    assert i18n.pick(None, 'fr-FR,fr;q=0.9') == 'en'
    assert i18n.pick('xx', None) == 'en'


def test_translate_with_placeholders():
    assert i18n.translate('Step {n} of {total}', 'de', n=2, total=5) == 'Schritt 2 von 5'
    assert i18n.translate('Step {n} of {total}', 'en', n=2, total=5) == 'Step 2 of 5'
    assert i18n.translate('Not translated anywhere', 'de') == 'Not translated anywhere'


def used_keys():
    keys = set()
    for path in [*ROOT.glob('templates/*.html'), *ROOT.glob('static/js/*.js'), *ROOT.glob('static/js/dashboard/*.js')]:
        text = path.read_text(encoding='utf-8')
        keys |= set(re.findall(r"""\bt\(\s*'((?:[^'\\]|\\.)*)'""", text))
    return {k.replace("\\'", "'") for k in keys}


def test_every_text_has_a_german_translation():
    table = json.loads((ROOT / 'translations/de.json').read_text(encoding='utf-8'))
    missing = sorted(used_keys() - set(table))
    assert not missing, f'missing in translations/de.json: {missing}'


def test_placeholders_survive_translation():
    table = json.loads((ROOT / 'translations/de.json').read_text(encoding='utf-8'))
    for english, german in table.items():
        assert set(re.findall(r'\{(\w+)\}', english)) == set(re.findall(r'\{(\w+)\}', german)), english


def test_pages_render_in_both_languages(monkeypatch):
    import app as vinyl
    monkeypatch.setattr(vinyl, '_listener_started', True)
    client = vinyl.app.test_client()
    english = client.get('/', headers={'Accept-Language': 'en-GB'}).get_data(as_text=True)
    german = client.get('/', headers={'Accept-Language': 'de-AT'}).get_data(as_text=True)
    assert '<html lang="en">' in english and 'Now playing' in english
    assert '<html lang="de">' in german and 'Jetzt läuft' in german
    client.set_cookie('vinyl_lang', 'en')
    assert 'Now playing' in client.get('/', headers={'Accept-Language': 'de'}).get_data(as_text=True)
    assert 'Step 1 of 6' in english and 'Schritt 1 von 6' in german
    assert 'appstore-badge-en.svg' in english and 'appstore-badge-de.svg' in german
    client.delete_cookie('vinyl_lang')
    assert '<title>Einstellungen · VINYL</title>' in client.get('/settings', headers={'Accept-Language': 'de'}).get_data(as_text=True)
