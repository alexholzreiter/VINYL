"""Persistent settings and admin login for the settings page.

Settings live in a JSON file (default ``data/settings.json``, mode 600).
Values saved through the settings page win over environment variables, which
remain as defaults so existing ``.env`` setups keep working.

Secrets (API keys) are write-only from the browser's point of view: the API
only ever returns a masked hint such as ``••••a1b2``.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from copy import deepcopy
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

PROVIDERS = ('audd', 'acrcloud', 'acoustid')
SECRET_FIELDS = ('audd_token', 'acrcloud_key', 'acrcloud_secret', 'acoustid_key')
PLAIN_FIELDS = ('station', 'silence_db', 'acrcloud_host', 'auto_return', 'side_end_seconds')

# environment variable used as the default for each field
ENV = {
    'station': 'VINYL_STATION',
    'silence_db': 'VINYL_SILENCE_DB',
    'auto_return': 'VINYL_AUTO_RETURN',
    'acrcloud_host': 'VINYL_ACRCLOUD_HOST',
    'audd_token': 'VINYL_AUDD_TOKEN',
    'acrcloud_key': 'VINYL_ACRCLOUD_KEY',
    'acrcloud_secret': 'VINYL_ACRCLOUD_SECRET',
    'acoustid_key': 'VINYL_ACOUSTID_KEY',
}
DEFAULTS = {
    'station': 'VINYL Radio',
    'silence_db': -48.0,
    'acrcloud_host': '',
    # the turntable lifts the arm by itself at the end of a side (no run-out click to hear)
    'auto_return': False,
    # how long it has to stay silent before VINYL calls it the end of a side
    'side_end_seconds': 120,
    # order matters: the first provider is asked first
    'providers': [{'id': 'audd', 'enabled': True}, {'id': 'acrcloud', 'enabled': True},
                  {'id': 'acoustid', 'enabled': False}],
}


def mask(value: str | None) -> str | None:
    if not value:
        return None
    return '••••' + value[-4:] if len(value) > 8 else '••••'


class SettingsStore:
    def __init__(self, path: str | os.PathLike, env=os.environ):
        self.path = Path(path)
        self.env = env
        self.lock = threading.RLock()
        self._signature = None
        self.data = self._load()
        self._failed_logins: list[float] = []

    def _stat(self):
        try:
            st = self.path.stat()
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def _fresh(self):
        """Pick up edits made to the file by someone else (another process, a script),
        so a later save from this process doesn't overwrite them with stale data."""
        if self._stat() != self._signature:
            self.data = self._load()

    # ── persistence ──────────────────────────────────────────────────────────
    def _load(self) -> dict:
        self._signature = self._stat()
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            # never lose a broken file silently: keep it aside and start fresh
            self.path.rename(self.path.with_suffix(f'.broken-{int(time.time())}'))
            return {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, self.path)
        self._signature = self._stat()

    # ── values ───────────────────────────────────────────────────────────────
    def get(self, key: str):
        with self.lock:
            self._fresh()
            if key in self.data.get('values', {}):
                return self.data['values'][key]
            env_value = self.env.get(ENV.get(key, ''), '')
            if env_value:
                if key == 'silence_db':
                    return float(env_value)
                if key == 'auto_return':
                    return env_value.strip().lower() in ('1', 'true', 'yes', 'on')
                return env_value
            return deepcopy(DEFAULTS.get(key))

    def saved(self, key: str):
        """Only what was saved through the settings page (no env/default fallback)."""
        with self.lock:
            self._fresh()
            return self.data.get('values', {}).get(key) or None

    def providers(self) -> list[dict]:
        """Provider order with enabled flags; unknown/missing providers are appended disabled."""
        with self.lock:
            self._fresh()
            saved = self.data.get('values', {}).get('providers') or DEFAULTS['providers']
            seen = [p['id'] for p in saved if p.get('id') in PROVIDERS]
            order = [{'id': p['id'], 'enabled': bool(p.get('enabled'))} for p in saved if p.get('id') in PROVIDERS]
            order += [{'id': pid, 'enabled': False} for pid in PROVIDERS if pid not in seen]
            return order

    def update(self, changes: dict) -> None:
        """Apply a partial update. Secrets: a string sets, '' deletes, absent keeps."""
        with self.lock:
            self._fresh()
            values = self.data.setdefault('values', {})
            for key in PLAIN_FIELDS:
                if key in changes:
                    value = changes[key]
                    if key == 'silence_db':
                        value = max(-80.0, min(-20.0, float(value)))
                    elif key == 'auto_return':
                        value = value is True
                    elif key == 'side_end_seconds':
                        value = int(max(60, min(600, float(value))))
                    else:
                        value = str(value).strip()[:120]
                    values[key] = value
            for key in SECRET_FIELDS:
                if key in changes:
                    value = str(changes[key] or '').strip()
                    if value:
                        values[key] = value[:200]
                    else:
                        values.pop(key, None)
            if 'providers' in changes:
                order = [{'id': p['id'], 'enabled': bool(p.get('enabled'))}
                         for p in changes['providers'] if isinstance(p, dict) and p.get('id') in PROVIDERS]
                if len({p['id'] for p in order}) != len(order):
                    raise ValueError('duplicate provider')
                values['providers'] = order
            self._save()

    def public(self) -> dict:
        """Everything the settings page may see: plain values plus masked secrets."""
        with self.lock:
            self._fresh()
            return {
                **{key: self.get(key) for key in PLAIN_FIELDS},
                'providers': self.providers(),
                'secrets': {key: mask(self.get(key)) for key in SECRET_FIELDS},
                'usage': self.usage(),
            }

    # ── usage counters (per provider, per calendar month) ────────────────────
    def count_request(self, provider: str):
        month = time.strftime('%Y-%m')
        with self.lock:
            self._fresh()
            usage = self.data.setdefault('usage', {})
            entry = usage.get(provider)
            if not entry or entry.get('month') != month:
                entry = usage[provider] = {'month': month, 'count': 0}
            entry['count'] += 1
            self._save()

    def usage(self) -> dict:
        month = time.strftime('%Y-%m')
        with self.lock:
            self._fresh()
            return {pid: (e['count'] if e.get('month') == month else 0)
                    for pid, e in self.data.get('usage', {}).items()}

    # ── admin auth ───────────────────────────────────────────────────────────
    @property
    def has_password(self) -> bool:
        with self.lock:
            self._fresh()
            return bool(self.data.get('admin_hash'))

    def set_password(self, password: str):
        if len(password) < 6:
            raise ValueError('Das Passwort braucht mindestens 6 Zeichen.')
        with self.lock:
            self._fresh()
            self.data['admin_hash'] = generate_password_hash(password)
            # rotating the session key logs out every other browser
            self.data['secret_key'] = secrets.token_hex(32)
            self._save()

    def check_password(self, password: str) -> bool:
        now = time.monotonic()
        with self.lock:
            self._fresh()
            self._failed_logins = [t for t in self._failed_logins if now - t < 300]
            if len(self._failed_logins) >= 5:
                raise PermissionError('Zu viele Fehlversuche. Bitte in ein paar Minuten erneut probieren.')
            ok = self.has_password and check_password_hash(self.data['admin_hash'], password)
            if not ok:
                self._failed_logins.append(now)
            return ok

    def reset_password(self):
        with self.lock:
            self._fresh()
            self.data.pop('admin_hash', None)
            self.data['secret_key'] = secrets.token_hex(32)
            self._save()

    def secret_key(self) -> str:
        with self.lock:
            self._fresh()
            if not self.data.get('secret_key'):
                self.data['secret_key'] = secrets.token_hex(32)
                self._save()
            return self.data['secret_key']


def default_path() -> Path:
    return Path(os.environ.get('VINYL_SETTINGS_FILE', Path(__file__).parent / 'data' / 'settings.json'))


if __name__ == '__main__':
    # Forgotten admin password: `python settings.py reset-password`, then set a new one in the browser.
    if sys.argv[1:] == ['reset-password']:
        SettingsStore(default_path()).reset_password()
        print('Admin-Passwort zurückgesetzt. Beim nächsten Öffnen der Einstellungen ein neues festlegen.')
    else:
        print('Usage: python settings.py reset-password')
