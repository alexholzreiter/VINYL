"""Languages of the dashboard: English, plus translations in ``translations/<lang>.json``.

The English text is its own key (as with gettext): ``t("Now playing")`` returns the
translation for the visitor's language, or the English text when there is none.
Placeholders are written ``{name}`` and filled from keyword arguments.

The language comes from the ``vinyl_lang`` cookie (set in the settings), else from the
browser's Accept-Language header.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT = 'en'
COOKIE = 'vinyl_lang'
_DIR = Path(__file__).parent / 'translations'


def _load() -> dict[str, dict[str, str]]:
    tables = {DEFAULT: {}}
    for path in sorted(_DIR.glob('*.json')):
        tables[path.stem] = json.loads(path.read_text(encoding='utf-8'))
    return tables


TABLES = _load()
LANGUAGES = sorted(TABLES)          # e.g. ['de', 'en']


def pick(cookie: str | None, accept_language: str | None) -> str:
    """The language to use: the visitor's choice, else the browser's preference."""
    if cookie in TABLES:
        return cookie
    for part in (accept_language or '').split(','):
        code = part.split(';')[0].strip().lower()[:2]
        if code in TABLES:
            return code
    return DEFAULT


def translate(text: str, lang: str, **values) -> str:
    result = TABLES.get(lang, {}).get(text, text)
    return result.format(**values) if values else result
