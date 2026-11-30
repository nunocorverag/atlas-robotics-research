"""Offline radar imports, review persistence and research links."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from atlas import radar
from atlas.store import connect, entity


def cohort_file(tmp, items):
    path = Path(tmp) / 'cohort.json'
    path.write_text(json.dumps({'cohort': {'key': 'synthetic', 'name': 'Synthetic cohort',
                                         'source_url': 'https://example.test/list', 'source_quote': 'Test list'},
                                'entries': items}))
    return path


def test_radar_reimport_preserves_revision_and_alias_link():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        eid = entity(db, 'Synthetic Company', aliases=['Sample'])
        path = cohort_file(tmp, [{'name': 'Sample', 'tagline': 'Robot completo', 'layer': 'robot_completo'}])
        assert radar.import_cohort(db, path) == 1
        item = radar.entries(db)[0]
        assert item['entity_id'] == eid and item['status'] == 'en_base'
        radar.correct_layer(db, item['id'], 'software', 'Human review')
        radar.import_cohort(db, path)
        item = radar.entries(db)[0]
        assert item['layer'] == 'software' and item['layer_origin'] == 'revision'
        assert item['layer_reason'] == 'Human review'
        assert len(radar.entries(db)) == 1
        assert radar.counts(db)['synthetic']['software'] == 1
        assert radar.robot_share(radar.entries(db)) == (0, 1)
        assert radar.robot_share([]) == (0, 0)


def test_radar_no_tagline_no_classification_and_closed_output():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        path = cohort_file(tmp, [{'name': 'Name Only', 'tagline': '', 'layer': 'robot_completo'},
                                 {'name': 'Described', 'tagline': 'Vende software'},
                                 {'name': 'Reviewed', 'tagline': 'Ambiguous'}])
        radar.import_cohort(db, path)
        reviewed = radar.entries(db)[2]
        radar.correct_layer(db, reviewed['id'], 'sin_clasificar', 'Needs review')
        model = Mock(return_value={'layer': 'software', 'reason': 'Vende software\npor licencia.'})
        assert radar.classify_entries(db, writer=model) == 1
        assert model.call_count == 1
        assert 'Name Only' not in model.call_args.args[0]
        assert model.call_args.args[1]['properties']['layer']['enum'] == list(radar.LAYERS)
        items = {e['name']: e for e in radar.entries(db)}
        assert items['Name Only']['layer'] == 'sin_clasificar'
        assert items['Described']['layer_origin'] == 'modelo'
        radar.import_cohort(db, path)
        assert next(e for e in radar.entries(db) if e['name'] == 'Described')['layer'] == 'software'
        assert '\n' not in items['Described']['layer_reason']
        assert radar.classify_entries(db, cohort='absent', writer=model) == 0
        db.execute("UPDATE radar_entries SET layer='sin_clasificar' WHERE name='Described'")
        try:
            radar.classify_entries(db, writer=lambda p, s: {'layer': 'invalid', 'reason': 'Invalid'})
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid layer accepted')


def test_radar_promotes_later_and_links_research_before_work():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        radar.import_cohort(db, cohort_file(tmp, [{'name': 'Sample', 'tagline': 'Software'},
                                                 {'name': 'Other', 'tagline': 'Components'}]))
        selected = next(e for e in radar.entries(db) if e['name'] == 'Sample')
        def fake(db, prompt, backend, max_entities, on_start):
            assert 'Sample' in prompt and 'Other' not in prompt
            assert backend == 'codex' and max_entities == 1
            db.execute("INSERT INTO jobs(id,status) VALUES('radar-demo','running')")
            on_start('radar-demo')
            assert db.execute('SELECT job_id FROM radar_entry_jobs').fetchone()[0] == 'radar-demo'
            entity(db, 'Sample')
            return {'job': 'radar-demo'}
        with patch('atlas.requests.research', side_effect=fake):
            radar.research_entries(db, [selected['id']], 'codex')
        assert next(e for e in radar.entries(db) if e['id'] == selected['id'])['status'] == 'en_base'
        assert len(list(db.execute('SELECT * FROM radar_entry_jobs'))) == 1


def test_radar_failed_research_can_retry_and_records_selection():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        radar.import_cohort(db, cohort_file(tmp, [{'name': 'Sample', 'tagline': 'Software'}]))
        selected = radar.entries(db)[0]['id']
        def fail(db, prompt, backend, max_entities, on_start):
            db.execute("INSERT INTO jobs(id,status) VALUES('radar-fail','failed')")
            on_start('radar-fail')
            raise RuntimeError('Synthetic research failure')
        with patch('atlas.requests.research', side_effect=fail):
            try:
                radar.research_entries(db, [selected])
            except RuntimeError:
                pass
        radar.refresh_links(db)
        assert radar.entries(db)[0]['status'] == 'nueva'
        assert db.execute('SELECT job_id FROM radar_entry_jobs').fetchone()[0] == 'radar-fail'
