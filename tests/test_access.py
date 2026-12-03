"""Offline access checks, persistent quotas and local UI bypass."""
import json
import sqlite3
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from atlas.access import ACCESS_REQUIRED, AccessBudget, access_codes, daily_cap
from atlas.models import RUNTIME, before_call, gemini

CODES = {'fake-guest': {'name': 'Invitado', 'max_calls': 2},
         'fake-other': {'name': 'Otro', 'max_calls': 10}}


def test_valid_code_and_constant_time_comparisons():
    import hmac
    with TemporaryDirectory() as temporary, patch('atlas.access.hmac.compare_digest', wraps=hmac.compare_digest) as compare:
        budget = AccessBudget('fake-guest', CODES, path=Path(temporary) / 'usage.db')
        assert budget.name == 'Invitado'
        assert budget.remaining == 2
        assert budget.reason() is None
        assert compare.call_count == len(CODES)
        budget.consume()
        assert budget.remaining == 1


def test_invalid_code_denies_model_before_network():
    for code in ('', 'wrong', 'fake-guest ', 'código'):
        budget = AccessBudget(code, CODES)
        token = RUNTIME.set({'key': 'fake-key', 'default': 'gemini', 'budget': budget})
        try:
            assert budget.reason() == ACCESS_REQUIRED
            with patch('atlas.models.urlopen') as send:
                try:
                    gemini('Pregunta')
                except RuntimeError as exc:
                    assert str(exc) == ACCESS_REQUIRED
                else:
                    raise AssertionError('Invalid access accepted')
                send.assert_not_called()
        finally:
            RUNTIME.reset(token)


def test_per_code_exhaustion_and_digest_only_storage():
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'usage.db'
        budget = AccessBudget('fake-guest', CODES, path=path)
        budget.consume()
        budget.consume()
        assert budget.remaining == 0
        assert 'agotado' in budget.reason()
        try:
            budget.consume()
        except RuntimeError:
            pass
        else:
            raise AssertionError('Exhausted code accepted')
        assert AccessBudget('fake-guest', CODES, path=path).remaining == 0
        assert AccessBudget('fake-other', CODES, path=path).remaining == 10
        with sqlite3.connect(path) as db:
            row = db.execute('SELECT code_hash, calls FROM model_usage').fetchone()
            assert row[0] == budget.identity and row[1] == 2
            assert 'fake-guest' not in str(list(db.iterdump()))


def test_daily_cap_shared_across_codes_and_resets_at_utc_day():
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'usage.db'
        first = AccessBudget('fake-guest', CODES, cap=1, path=path)
        other = AccessBudget('fake-other', CODES, cap=1, path=path)
        with patch.object(AccessBudget, '_day', return_value='2026-12-01'):
            first.consume()
            assert 'diario' in other.reason()
            try:
                other.consume()
            except RuntimeError:
                pass
            else:
                raise AssertionError('Daily cap ignored')
        with patch.object(AccessBudget, '_day', return_value='2026-12-02'):
            assert other.reason() is None
            other.consume()
            assert first.remaining == 1


def test_concurrent_sessions_cannot_overrun_daily_cap():
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'usage.db'
        def consume(index):
            budget = AccessBudget('fake-other', CODES, cap=3, path=path)
            try:
                budget.consume()
                return 1
            except RuntimeError:
                return 0
        with ThreadPoolExecutor(8) as workers:
            assert sum(workers.map(consume, range(16))) == 3


def test_secrets_table_json_and_invalid_configuration():
    secrets = tomllib.loads('[access_codes.fake-guest]\nname="Invitado"\nmax_calls=2\n')
    with patch.dict('os.environ', {}, clear=True):
        assert access_codes(secrets) == {'fake-guest': CODES['fake-guest']}
        assert daily_cap() == 100
        assert daily_cap({'ATLAS_DAILY_CAP': 5}) == 5
    with patch.dict('os.environ', {'ATLAS_ACCESS_CODES': json.dumps(CODES), 'ATLAS_DAILY_CAP': '3'}, clear=True):
        assert access_codes(secrets) == CODES
        assert daily_cap() == 3
    for invalid in ('{', '[]', '{"bad": {"name":"X", "max_calls":true}}'):
        with patch.dict('os.environ', {'ATLAS_ACCESS_CODES': invalid}, clear=True):
            assert access_codes(secrets) == {}


def test_local_mode_bypasses_access_and_cloud_requires_it():
    from atlas.ui import cloud
    for backend in ('claude', 'codex', 'ollama'):
        with patch.object(cloud, 'st') as ui, patch.object(cloud, 'local_backends', return_value=[backend]):
            ui.secrets = {}
            runtime = cloud.configure()
            try:
                assert runtime['budget'] is None
                assert cloud.ready()
                ui.sidebar.text_input.assert_not_called()
                before_call()
            finally:
                RUNTIME.set(None)
    with TemporaryDirectory() as usage_tmp, patch('atlas.access.ROOT', Path(usage_tmp)), \
            patch.object(cloud, 'st') as ui, patch.object(cloud, 'local_backends', return_value=[]), \
            patch.dict('os.environ', {'ATLAS_ACCESS_CODES': json.dumps(CODES)}, clear=True):
        ui.secrets = {'GEMINI_API_KEY': 'fake-key'}
        ui.session_state = {}
        ui.sidebar.text_input.return_value = 'wrong'
        runtime = cloud.configure()
        try:
            assert not cloud.ready(show_message=False)
            assert runtime['budget'].reason() == ACCESS_REQUIRED
            assert ui.sidebar.text_input.call_args.kwargs['type'] == 'password'
        finally:
            RUNTIME.set(None)


def test_failed_attempts_lock_after_daily_limit():
    from atlas.access import FailedAttempts
    with TemporaryDirectory() as tmp:
        attempts = FailedAttempts(path=Path(tmp) / 'usage.db', daily_limit=3)
        assert not attempts.locked()
        for _ in range(3):
            attempts.record()
        assert attempts.count() == 3
        assert attempts.locked()


def test_failed_attempts_store_no_code_text():
    from atlas.access import FailedAttempts
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'usage.db'
        FailedAttempts(path=path).record()
        rows = sqlite3.connect(path).execute('SELECT * FROM failed_codes').fetchall()
        assert len(rows) == 1 and len(rows[0]) == 2
