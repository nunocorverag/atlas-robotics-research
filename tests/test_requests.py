"""Offline inbox tests with synthetic messages and isolated databases."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from atlas import requests as inbox
from atlas.store import ROOT, connect, entity, add_fact

FIXTURE = ROOT / 'tests/fixtures/advisor_chat.txt'


def ingest(db, path=FIXTURE, **kwargs):
    return inbox.ingest_chat(db, path, model=lambda p: 'Programa de robótica', **kwargs)


def test_chat_parser():
    messages = inbox.parse_chat(FIXTURE.read_text(), '/tmp/synthetic_media')
    assert len(messages) == 10
    assert messages[1]['ts'] == '2026-10-25T06:23:00'
    assert '\nTambién busca' in messages[1]['body']
    assert messages[0]['from_advisor'] == 0
    assert messages[2]['media_kind'] == 'imagen'
    assert messages[2]['media_path'] == '/tmp/synthetic_media/IMG-20261025-WA0004.jpg'
    assert messages[3]['media_kind'] == 'documento'
    assert {m['media_kind'] for m in messages} >= {'audio', 'video', 'llamada', 'mensaje eliminado'}
    assert not any('ignorada' in m['body'] for m in messages)
    assert inbox.parse_chat('10/25/2026, 13:10 - Alex: listo')[0]['ts'].endswith('13:10:00')


def test_chat_grouping_status_and_newer_export():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        counts = ingest(db)
        assert counts['new_messages'] == 10 and counts['new_requests'] == 2
        requests = list(reversed(inbox.list_requests(db)))
        first, second = requests
        assert first['status'] == 'en_curso' and second['status'] == 'pendiente'
        assert first['closed_ts'] == second['opened_ts']
        assert len(inbox.request_messages(db, first['id'])) == 8
        assert ingest(db) == {'new_messages': 0, 'new_requests': 0, 'leads': 0, 'matches': 0}
        inbox.set_status(db, first['id'], 'respondido')
        newer = Path(tmp) / 'newer.txt'
        newer.write_text(FIXTURE.read_text() + '10/25/26, 1:30 PM - Alex: Va, profe.\n')
        assert ingest(db, newer)['new_messages'] == 1
        assert db.execute('SELECT status FROM requests WHERE id=?', (second['id'],)).fetchone()[0] == 'en_curso'
        newer.write_text(FIXTURE.read_text() + '10/25/26, 1:30 PM - Alex: Va, profe.\n'
                         '10/25/26, 7:00 PM - Dr. Rivera: Otra cosa\n'
                         '10/26/26, 1:01 AM - Dr. Rivera: Nuevo encargo\n')
        counts = ingest(db, newer)
        assert counts['new_messages'] == 2 and counts['new_requests'] == 1
        assert db.execute('SELECT status FROM requests WHERE id=?', (first['id'],)).fetchone()[0] == 'respondido'
        assert db.execute('SELECT status FROM requests WHERE id=?', (second['id'],)).fetchone()[0] == 'pendiente'
        assert ingest(db, newer)['new_messages'] == 0
        assert len(inbox.list_requests(db)) == 3
        assert len(inbox.list_requests(db, 'respondido')) == 1
        assert inbox.make_title('Texto inicial', Mock(side_effect=OSError())) == 'Texto inicial'


def test_chat_lead_matching_promotion_and_ocr_cache():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        eid = entity(db, 'Unitree Robotics', aliases=['Unitree'])
        entity(db, 'NVIDIA')
        entity(db, 'Tree')
        image = Path(tmp) / 'IMG-20261025-WA0004.jpg'
        image.write_bytes(b'synthetic image placeholder')
        ocr = {'text': 'Programa Seed Demo', 'entities': [{'name': 'Seed Demo', 'tagline': 'Programa sintético'},
                                                       {'name': 'unitree', 'tagline': 'Robots'}]}
        with patch.object(inbox.ResearchBackend, 'run', return_value=ocr) as model:
            counts = ingest(db, media=tmp, ocr=True)
            assert counts['leads'] == 1 and counts['matches'] == 2
            assert model.call_count == 1
            assert model.call_args.kwargs['read_path'] == str(image)
            ingest(db, media=tmp, ocr=True)
            assert model.call_count == 1
        lead = dict(db.execute('SELECT * FROM leads').fetchone())
        assert lead['name'] == 'Seed Demo' and lead['status'] == 'nueva'
        assert db.execute('SELECT COUNT(*) FROM request_entities WHERE entity_id=?', (eid,)).fetchone()[0] == 1
        promoted = entity(db, 'Seed Demo')
        ingest(db)
        lead = db.execute('SELECT * FROM leads').fetchone()
        assert lead['entity_id'] == promoted and lead['status'] == 'en_base'
        assert db.execute('SELECT COUNT(*) FROM leads').fetchone()[0] == 1


def test_request_research_links_before_network_and_selection():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        ingest(db)
        rid = inbox.list_requests(db)[-1]['id']
        for name in ('Seed Demo', 'Other Demo'):
            db.execute('INSERT INTO leads(name,request_id) VALUES(?,?)', (name, rid))
        leads = list(db.execute('SELECT id FROM leads ORDER BY id'))
        def fake_research(db, prompt, backend, max_entities, on_start):
            assert 'Seed Demo' in prompt and 'Other Demo' not in prompt
            assert 'Revisa Unitree' in prompt and 'Lo reviso, profe.' not in prompt
            assert backend == 'codex' and max_entities == 2
            db.execute("INSERT INTO jobs(id,status) VALUES('demo','running')")
            on_start('demo')
            assert db.execute('SELECT job_id FROM leads WHERE id=?', (leads[0][0],)).fetchone()[0] == 'demo'
            return {'job': 'demo'}
        with patch.object(inbox, 'research', side_effect=fake_research):
            inbox.research_leads(db, rid, 'codex', 2, [leads[0][0]])
        assert [r[0] for r in db.execute('SELECT status FROM leads ORDER BY id')] == ['investigando', 'nueva']
        def fail(db, prompt, backend, max_entities, on_start):
            db.execute("INSERT INTO jobs(id,status) VALUES('failed-demo','failed')")
            on_start('failed-demo')
            raise RuntimeError('synthetic failure')
        with patch.object(inbox, 'research', side_effect=fail):
            try:
                inbox.research_leads(db, rid)
            except RuntimeError:
                pass
        assert db.execute('SELECT job_id FROM leads WHERE id=?', (leads[1][0],)).fetchone()[0] == 'failed-demo'


def test_request_reply_dash_guard_and_scope():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        ingest(db)
        rid = inbox.list_requests(db)[-1]['id']
        eid = entity(db, 'Unitree')
        other = entity(db, 'Unrelated')
        db.execute('INSERT INTO request_entities VALUES(?,?)', (rid, eid))
        add_fact(db, {'field': 'robots', 'value': 50, 'quote': '50 robots'}, eid, verification='verified')
        add_fact(db, {'field': 'robots', 'value': 99, 'quote': '99 robots'}, other, verification='verified')
        model = Mock(side_effect=['Profe\u2014 reviso la información.', 'Profe, reviso la información.'])
        text = inbox.draft_reply(db, rid, model=model)
        assert text == 'Profe, reviso la información.' and model.call_count == 2
        evidence = json.loads(model.call_args_list[0].args[0].split('\n', 1)[1])
        assert len(evidence['facts']) == 1 and evidence['facts'][0]['value'] == '50'
        model = Mock(return_value='Profe\u2013 gracias.')
        assert inbox.draft_reply(db, rid, model=model) == 'Profe, gracias.'
        assert model.call_count == 2
        assert db.execute('SELECT reply_draft FROM requests WHERE id=?', (rid,)).fetchone()[0] == 'Profe, gracias.'
        try:
            inbox.draft_reply(db, rid, model=lambda p: 'Encontré 99 robots.')
        except ValueError:
            pass
        else:
            raise AssertionError('Unsupported number accepted')


def test_ocr_adapter_restricts_read_and_uses_configured_model():
    import subprocess
    from atlas.models import ResearchBackend
    backend = ResearchBackend('claude', models={'claude': 'haiku'})
    response = subprocess.CompletedProcess([], 0, json.dumps({'structured_output': {'text': 'Demo', 'entities': []}}), '')
    with patch('atlas.models.subprocess.run', return_value=response) as run:
        result = backend.run('Read the synthetic image', inbox.OCR_SCHEMA, writing=True,
                             read_path='/tmp/synthetic.jpg')
    assert result == {'text': 'Demo', 'entities': []}
    command = run.call_args.args[0]
    assert command[command.index('--model') + 1] == 'haiku'
    assert command[command.index('--allowedTools') + 1] == 'Read(//tmp/synthetic.jpg)'
    assert command[command.index('--add-dir') + 1] == '/tmp'


def test_invalid_ocr_does_not_break_ingestion():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        (Path(tmp) / 'IMG-20261025-WA0004.jpg').write_bytes(b'synthetic placeholder')
        with patch.object(inbox.ResearchBackend, 'run', return_value={'text': 'Demo', 'entities': None}):
            assert ingest(db, media=tmp, ocr=True)['new_requests'] == 2
        assert db.execute('SELECT COUNT(*) FROM media_text').fetchone()[0] == 0
