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
            assert 'Grid fail: 31' in result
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
