import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory


def fake_turso(path):
    """Answer Turso pipeline requests from a local SQLite file."""
    def send(statements):
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        results = []
        with db:
            for sql, args in statements:
                cursor = db.execute(sql, args)
                results.append([dict(r) for r in cursor.fetchall()] if cursor.description else [])
        db.close()
        return results
    return send


def test_remote_copy_survives_a_wiped_container(monkeypatch):
    import atlas.remote as remote
    from atlas.store import connect
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        main, usage, cloud = root / 'a.db', root / 'usage.db', root / 'turso.db'
        monkeypatch.setattr(remote, '_send', fake_turso(cloud))
        monkeypatch.setattr(remote, '_restored', False)
        monkeypatch.setattr(remote, 'USAGE_DB', usage)
        report = root / 'eval.md'
        report.write_text('# Evaluation', encoding='utf-8')
        with connect(main) as db:
            db.execute("INSERT INTO jobs(id, kind, prompt, status, shared) VALUES ('j1', 'analysis', 'q', 'done', 1)")
            db.execute("INSERT INTO jobs(id, kind, prompt, status, shared) VALUES ('j2', 'analysis', 'q', 'running', 1)")
            db.execute("INSERT INTO idea_evaluations(idea, created_at, json, md_path, shared) VALUES ('idea', 'now', '{}', ?, 1)",
                       (str(report),))
        with sqlite3.connect(usage) as db:
            db.execute('CREATE TABLE model_usage (code_hash TEXT, utc_day TEXT, calls INTEGER NOT NULL, PRIMARY KEY(code_hash, utc_day))')
            db.execute("INSERT INTO model_usage VALUES ('h', '2026-12-03', 3)")
        remote.save(main_db=main, usage_db=usage, wait=True)
        # the container restarts: local files are gone
        main.unlink(); usage.unlink(); report.unlink()
        with connect(main) as db:
            pass
        restored = remote.restore(main_db=main, usage_db=usage)
        assert restored == 4
        with sqlite3.connect(main) as db:
            assert dict(db.execute('SELECT id, status FROM jobs').fetchall()) == {'j1': 'done', 'j2': 'failed'}
            assert db.execute('SELECT idea FROM idea_evaluations').fetchone()[0] == 'idea'
        with sqlite3.connect(usage) as db:
            assert db.execute('SELECT calls FROM model_usage').fetchone()[0] == 3
        assert report.read_text(encoding='utf-8') == '# Evaluation'
        assert remote.restore(main_db=main, usage_db=usage) == 0  # once per process


def test_remote_is_off_without_settings(monkeypatch):
    import atlas.remote as remote
    monkeypatch.setattr(remote, '_send', None)
    monkeypatch.delenv('TURSO_DATABASE_URL', raising=False)
    monkeypatch.delenv('TURSO_AUTH_TOKEN', raising=False)
    assert not remote.enabled()
    assert remote.restore() == 0
    monkeypatch.setenv('TURSO_DATABASE_URL', 'libsql://x.turso.io')
    monkeypatch.setenv('TURSO_AUTH_TOKEN', 't')
    assert remote.settings() == ('https://x.turso.io', 't')
