"""Private cloud access and durable, atomic model request accounting."""
import hashlib
import hmac
import json
import os
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone

from .store import ROOT

ACCESS_REQUIRED = ('Las consultas con modelo requieren un código de acceso. '
                   'La base se puede consultar libremente.')


def access_codes(secrets=None):
    """Read JSON from the environment or a Streamlit TOML table, failing closed."""
    try:
        codes = json.loads(os.environ['ATLAS_ACCESS_CODES']) if 'ATLAS_ACCESS_CODES' in os.environ else (secrets or {}).get('access_codes', {})
        if not isinstance(codes, Mapping):
            return {}
        return {code: dict(info) for code, info in codes.items()
                if isinstance(code, str) and code and isinstance(info, Mapping)
                and isinstance(info.get('name'), str)
                and type(info.get('max_calls')) is int and info['max_calls'] >= 0}
    except (ValueError, TypeError):
        return {}


def daily_cap(secrets=None):
    try:
        return max(0, int(os.environ.get('ATLAS_DAILY_CAP', (secrets or {}).get('ATLAS_DAILY_CAP', 100))))
    except (ValueError, TypeError):
        return 100


class AccessBudget:
    """Store only code digests and reserve each request before contacting a model."""

    def __init__(self, code, codes, cap=100, path=None):
        self.path = path if path is not None else ROOT / 'data/model_usage.db'
        self.cap = cap
        self.identity = None
        self.name = None
        self.maximum = 0
        candidate = (code or '').encode('utf-8')
        for configured, info in codes.items():
            if hmac.compare_digest(candidate, configured.encode('utf-8')):
                self.identity = hashlib.sha256(candidate).hexdigest()
                self.name = info['name']
                self.maximum = info['max_calls']

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute('CREATE TABLE IF NOT EXISTS model_usage (code_hash TEXT, utc_day TEXT, calls INTEGER NOT NULL, PRIMARY KEY(code_hash, utc_day))')
        try:
            with db:
                yield db
        finally:
            db.close()

    def _day(self):
        return datetime.now(timezone.utc).date().isoformat()

    def _counts(self, db, day=None):
        used = db.execute('SELECT COALESCE(SUM(calls),0) FROM model_usage WHERE code_hash=?', (self.identity,)).fetchone()[0]
        daily = db.execute('SELECT COALESCE(SUM(calls),0) FROM model_usage WHERE utc_day=?', (day or self._day(),)).fetchone()[0]
        return used, daily

    def _reason(self, used, daily):
        if used >= self.maximum:
            return 'Este código ha agotado sus consultas.'
        if daily >= self.cap:
            return 'Se alcanzó el límite diario de consultas. Intenta mañana.'
        return None

    @property
    def remaining(self):
        if self.identity is None:
            return 0
        with self._connect() as db:
            used, _ = self._counts(db)
        return max(0, self.maximum - used)

    def reason(self):
        if self.identity is None:
            return ACCESS_REQUIRED
        with self._connect() as db:
            return self._reason(*self._counts(db))

    def consume(self):
        if self.identity is None:
            raise RuntimeError(ACCESS_REQUIRED)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            day = self._day()
            reason = self._reason(*self._counts(db, day))
            if reason:
                raise RuntimeError(reason)
            db.execute('INSERT INTO model_usage VALUES (?,?,1) ON CONFLICT(code_hash,utc_day) DO UPDATE SET calls=calls+1',
                       (self.identity, day))
        from . import remote
        if remote.enabled() and self.path == remote.USAGE_DB:
            remote.save(wait=True)


MAX_SESSION_FAILURES = 5
MAX_DAILY_FAILURES = 30
LOCKED = ('Demasiados intentos con códigos no válidos. '
          'La entrada de códigos está bloqueada por ahora; la base se puede consultar libremente.')


class FailedAttempts:
    """Count failed code entries per UTC day across all sessions, storing no code text."""

    def __init__(self, path=None, daily_limit=MAX_DAILY_FAILURES):
        self.path = path if path is not None else ROOT / 'data/model_usage.db'
        self.daily_limit = daily_limit

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute('CREATE TABLE IF NOT EXISTS failed_codes (utc_day TEXT PRIMARY KEY, failures INTEGER NOT NULL)')
        try:
            with db:
                yield db
        finally:
            db.close()

    def _day(self):
        return datetime.now(timezone.utc).date().isoformat()

    def count(self):
        with self._connect() as db:
            row = db.execute('SELECT failures FROM failed_codes WHERE utc_day=?', (self._day(),)).fetchone()
        return row[0] if row else 0

    def record(self):
        with self._connect() as db:
            db.execute('INSERT INTO failed_codes VALUES (?,1) ON CONFLICT(utc_day) DO UPDATE SET failures=failures+1',
                       (self._day(),))
        from . import remote
        if remote.enabled() and self.path == remote.USAGE_DB:
            remote.save()

    def locked(self):
        return self.count() >= self.daily_limit
