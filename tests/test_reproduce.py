"""Integration checks for the public research artifact."""
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from atlas.reproduce import SNAPSHOT, headline, restore


def test_public_snapshot_round_trip_and_privacy_boundary():
    source = json.loads(SNAPSHOT.read_text())
    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'atlas.db'
        metadata = restore(SNAPSHOT, destination)
        with sqlite3.connect(destination) as db:
            assert db.execute('PRAGMA foreign_key_check').fetchall() == []
            for table, records in source.items():
                if table != '_meta':
                    assert db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == len(records)
            for table in ('chat_messages', 'requests', 'request_messages', 'media_text',
                          'leads', 'request_entities', 'jobs', 'job_facts',
                          'summary_versions', 'idea_evaluations', 'segment_summaries'):
                assert db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == 0
            result = headline(db, metadata)
            assert 'Companies (all company records): 107' in result
            assert 'Companies with a research segment: 89' in result
            assert 'Grid fail: 16' in result
            assert 'Companies with gross margin (visible evidence): 1' in result
        before = destination.read_bytes()
        try:
            restore(SNAPSHOT, destination)
        except FileExistsError:
            pass
        else:
            raise AssertionError('Existing database was overwritten')
        assert destination.read_bytes() == before


def test_restore_failure_leaves_no_partial_database():
    source = json.loads(SNAPSHOT.read_text())
    source['facts'][0]['entity_id'] = -999
    with TemporaryDirectory() as temporary:
        bad = Path(temporary) / 'bad.json'
        bad.write_text(json.dumps(source))
        destination = Path(temporary) / 'atlas.db'
        try:
            restore(bad, destination)
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError('Broken reference was accepted')
        assert not destination.exists()


def test_startup_bootstrap_restores_snapshot_and_preserves_existing_database():
    from atlas.reproduce import bootstrap

    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'data/atlas.db'
        assert bootstrap(destination) is True
        with sqlite3.connect(destination) as db:
            assert db.execute('SELECT COUNT(*) FROM entities WHERE kind="company"').fetchone()[0] == 107
            assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0
        before = destination.read_bytes()
        assert bootstrap(destination) is False
        assert destination.read_bytes() == before


def test_startup_bootstrap_without_snapshot_leaves_legacy_fallback_available():
    from atlas.reproduce import bootstrap

    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'data/atlas.db'
        assert bootstrap(destination, Path(temporary) / 'missing.json') is False
        assert not destination.exists()


def test_startup_bootstrap_rebuilds_its_own_database_when_the_snapshot_changes():
    import json as _json
    from atlas.reproduce import SNAPSHOT, bootstrap

    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        snapshot = root / 'snapshot.json'
        snapshot.write_bytes(SNAPSHOT.read_bytes())
        destination = root / 'data/atlas.db'
        assert bootstrap(destination, snapshot) is True
        with sqlite3.connect(destination) as db:
            db.execute("INSERT INTO jobs(id, kind) VALUES ('stale', 'research')")
        assert bootstrap(destination, snapshot) is False
        data = _json.loads(snapshot.read_text(encoding='utf-8'))
        data['_meta']['snapshot_date'] = 'changed'
        snapshot.write_text(_json.dumps(data), encoding='utf-8')
        assert bootstrap(destination, snapshot) is True
        with sqlite3.connect(destination) as db:
            assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0
            assert db.execute('SELECT COUNT(*) FROM entities WHERE kind="company"').fetchone()[0] == 107
        assert not (root / 'data/atlas.db-new').exists()


def test_startup_bootstrap_never_replaces_a_database_built_by_hand():
    from atlas.reproduce import bootstrap

    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'data/atlas.db'
        destination.parent.mkdir(parents=True)
        with sqlite3.connect(destination) as db:
            db.execute('CREATE TABLE local_only(x)')
        before = destination.read_bytes()
        assert bootstrap(destination) is False
        assert destination.read_bytes() == before
        assert not (destination.parent / 'atlas.db-snapshot').exists()


def test_startup_bootstrap_refreshes_a_managed_database_without_marker(monkeypatch):
    from atlas.reproduce import bootstrap

    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'data/atlas.db'
        assert bootstrap(destination) is True
        (destination.parent / 'atlas.db-snapshot').unlink()
        with sqlite3.connect(destination) as db:
            db.execute("INSERT INTO jobs(id, kind) VALUES ('stale', 'research')")
        assert bootstrap(destination) is False
        monkeypatch.setenv('ATLAS_MANAGED_DB', '1')
        assert bootstrap(destination) is True
        with sqlite3.connect(destination) as db:
            assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0
        assert bootstrap(destination) is False


def test_startup_bootstrap_keeps_the_old_database_when_a_rebuild_fails(monkeypatch):
    import atlas.reproduce as reproduce

    with TemporaryDirectory() as temporary:
        destination = Path(temporary) / 'data/atlas.db'
        snapshot = Path(temporary) / 'snapshot.json'
        snapshot.write_bytes(reproduce.SNAPSHOT.read_bytes())
        assert reproduce.bootstrap(destination, snapshot) is True
        before = destination.read_bytes()
        snapshot.write_text(snapshot.read_text(encoding='utf-8').replace('"_meta"', '"_broken"', 1), encoding='utf-8')
        assert reproduce.bootstrap(destination, snapshot) is False
        assert destination.read_bytes() == before
        assert not (destination.parent / 'atlas.db-new').exists()
