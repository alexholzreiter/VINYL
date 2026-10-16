"""The settings script must only use elements that exist in the settings markup
(a missing id once made the settings dialog fail to open)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def ids_in(path):
    return set(re.findall(r'id="([^"]+)"', (ROOT / path).read_text()))


def test_settings_script_ids_exist_in_markup():
    used = set(re.findall(r"\$\('#([\w-]+)'\)", (ROOT / 'static/js/settings.js').read_text()))
    missing = used - ids_in('templates/_settings_panel.html')
    assert not missing, f'settings.js uses ids missing from _settings_panel.html: {sorted(missing)}'


def test_dashboard_script_ids_exist_in_markup():
    markup = ids_in('templates/index.html') | ids_in('templates/_settings_panel.html')
    used = set()
    for script in ('static/js/main.js', 'static/js/dashboard/collection.js', 'static/js/dashboard/memory.js'):
        used |= set(re.findall(r"""(?:\$\(|querySelector\()['"]#([\w-]+)['"]""", (ROOT / script).read_text()))
    missing = used - markup
    assert not missing, f'dashboard scripts use ids missing from the markup: {sorted(missing)}'
