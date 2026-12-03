"""Offline idea evaluation guards, fallback and exports."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from atlas import evaluate as evaluation
from atlas.schemas import EVALUATION_SCHEMA, ANALYSIS_SCHEMA, TEXT, QUESTION_KEYS
from atlas.store import connect, entity, add_fact


def fixture(db, count=3):
    scope, facts = [], []
    for i in range(count):
        eid = entity(db, f'Synthetic Vision {i}', segment='computer vision', business_model='Vende visión')
        add_fact(db, {'field': 'clients', 'value': 10, 'quote': '10 clients',
                      'url': 'https://example.test/company'}, eid, verification='verified')
        add_fact(db, {'field': 'clients', 'value': 900, 'quote': '900 clients',
                      'url': 'https://example.test/hidden'}, eid, verification='fetch_failed')
        scope.append(dict(db.execute('SELECT * FROM entities WHERE id=?', (eid,)).fetchone()))
    facts = [dict(f) for f in db.execute("SELECT * FROM facts WHERE verification='verified'")]
    return scope, facts


def candidate(scope, facts):
    data = evaluation.fallback_evaluation('Visión para compradores', scope, facts)
    for question in data['questions'].values():
        question.update(answer=f"Hay 10 clientes [f{facts[0]['id']}].", verdict_class='pass', fact_ids=[facts[0]['id']])
    data.update(verdict_class='pass', verdict='Requiere prueba comercial.', cited_fact_ids=[facts[0]['id']])
    return data


def test_evaluation_schema_does_not_leak_enums():
    assert TEXT == {'type': 'string'}
    assert 'enum' not in EVALUATION_SCHEMA['properties']['idea_restated']
    assert 'enum' not in EVALUATION_SCHEMA['properties']['questions']['properties']['time']['properties']['answer']
    assert 'enum' not in ANALYSIS_SCHEMA['properties']['title']
    assert set(EVALUATION_SCHEMA['properties']['questions']['required']) == set(QUESTION_KEYS)
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        evaluation.validate(candidate(scope, facts))
        bad = candidate(scope, facts)
        bad['questions']['time']['verdict_class'] = 'invented'
        try:
            evaluation.validate(bad)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid enum accepted')


def test_evaluation_empty_fact_ids_and_overall_rule():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        data = candidate(scope, facts)
        data['questions']['time']['fact_ids'] = []
        data['questions']['margin']['fact_ids'] = [99999]
        flags = evaluation.guard_evaluation(data, facts, scope, [], [])
        assert data['questions']['time']['verdict_class'] == 'insufficient'
        assert data['questions']['margin']['verdict_class'] == 'insufficient'
        assert data['verdict_class'] == 'insufficient'
        assert flags['question_margin'] == [99999]
        data = candidate(scope, facts)
        data['questions']['time']['verdict_class'] = 'fail'
        evaluation.guard_evaluation(data, facts, scope, [], [])
        assert data['verdict_class'] != 'pass'


def test_evaluation_fewer_than_three_visible_companies():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db, 2)
        data = candidate(scope, facts)
        hidden = entity(db, 'Hidden vision', segment='computer vision')
        scope.append(dict(db.execute('SELECT * FROM entities WHERE id=?', (hidden,)).fetchone()))
        flags = evaluation.guard_evaluation(data, facts, scope, [], [])
        assert data['verdict_class'] == 'insufficient'
        assert '2 empresas' in flags['coverage']
        assert '2 empresas' in data['verdict']


def test_evaluation_guards_scope_methods_crowding_and_one_repair():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        data = candidate(scope, facts)
        data['verdict'] = '999 ventas\u2014 [f99999].'
        data['comparables'].append({**data['comparables'][0], 'name': 'Outside pack'})
        data['time_method'] = {'id': 'missing', 'why': 'Un método'}
        data['crowding'] = {'layer': 'software', 'count': 999, 'names': ['Invented']}
        calls = []
        def repair(text, errors, kind):
            calls.append((text, errors, kind))
            return text
        flags = evaluation.guard_evaluation(data, facts, scope, [{'name': 'Radar sample', 'layer': 'software'}], [], repair)
        assert len(calls) == 1
        assert any(isinstance(v, dict) and v.get('dash') for v in flags.values())
        assert data['time_method'] is None
        assert data['crowding'] == {'layer': 'software', 'count': 1, 'names': ['Radar sample']}
        assert all(c['name'] != 'Outside pack' for c in data['comparables'])


def test_evaluation_persists_exports_with_fake_writer_and_visible_pack():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        original = candidate(scope, facts)
        def writer(prompt, schema):
            assert '900 clients' not in prompt
            assert schema is EVALUATION_SCHEMA
            return copy.deepcopy(original)
        with patch('atlas.evaluate.shutil.which', return_value=None):
            result = evaluation.evaluate(db, 'visión', writer=writer, output_dir=tmp)
        saved = db.execute('SELECT * FROM idea_evaluations').fetchone()
        assert saved['verdict_class'] == 'pass'
        assert Path(saved['md_path']).is_file()
        assert Path(result['json']).is_file()
        assert db.execute('SELECT status FROM jobs WHERE id=?', (result['job'],)).fetchone()[0] == 'done'
        payload = json.loads(saved['json'])
        assert len(payload['fact_ids']) == 3
        assert 'word_export' in payload['guards']
        assert 'Citas verificadas' in Path(saved['md_path']).read_text()
        assert original == candidate(scope, facts)


def test_evaluation_writer_failure_and_empty_retrieval_fallback():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        def writer(prompt, schema):
            raise RuntimeError('Synthetic offline failure')
        with patch('atlas.evaluate.shutil.which', return_value=None):
            result = evaluation.evaluate(db, 'An unmatched idea', writer=writer, output_dir=tmp)
        saved = db.execute('SELECT * FROM idea_evaluations').fetchone()
        assert saved['verdict_class'] == 'insufficient'
        payload = json.loads(saved['json'])
        assert 'writer' in payload['guards'] and 'coverage' in payload['guards']
        assert payload['output']['comparables'] == []
        assert Path(result['markdown']).is_file()


def test_evaluation_word_export_and_failed_export_are_explicit():
    import subprocess
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        def writer(prompt, schema):
            return candidate(scope, facts)
        def export(command, **kwargs):
            Path(command[command.index('-o') + 1]).write_bytes(b'Synthetic Word document')
        with patch('atlas.evaluate.shutil.which', return_value='/synthetic/pandoc'), patch(
                'atlas.evaluate.subprocess.run', side_effect=export):
            result = evaluation.evaluate(db, 'visión', writer=writer, output_dir=tmp)
        assert Path(result['docx']).read_bytes() == b'Synthetic Word document'
        with patch('atlas.evaluate.shutil.which', return_value='/synthetic/pandoc'), patch(
                'atlas.evaluate.subprocess.run', side_effect=subprocess.CalledProcessError(1, 'pandoc')):
            failed = evaluation.evaluate(db, 'visión', writer=writer, output_dir=tmp)
        assert failed['docx'] is None and 'word_export' in failed['guards']
        assert Path(failed['markdown']).is_file()
        assert failed['markdown'] != result['markdown']


def test_evaluation_timeout_falls_back_and_guards_repair_after_retry():
    import subprocess
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        def timeout(prompt, schema):
            raise subprocess.TimeoutExpired('synthetic-writer', 1)
        with patch('atlas.evaluate.shutil.which', return_value=None):
            result = evaluation.evaluate(db, 'visión', writer=timeout, output_dir=tmp)
        assert 'writer' in result['guards']
        calls = []
        def retry(prompt, schema):
            calls.append(schema)
            if len(calls) == 1:
                raise ValueError('Malformed JSON')
            if schema is evaluation.TEXT_SCHEMA:
                return {'text': 'Requiere prueba comercial.'}
            data = candidate(scope, facts)
            data['verdict'] = '999 ventas.'
            return data
        with patch('atlas.evaluate.shutil.which', return_value=None):
            result = evaluation.evaluate(db, 'visión', writer=retry, output_dir=tmp)
        assert len(calls) == 3 and calls[-1] is evaluation.TEXT_SCHEMA
        saved = json.loads(db.execute('SELECT json FROM idea_evaluations WHERE id=?',
                                     (result['evaluation'],)).fetchone()[0])
        assert saved['output']['verdict'] == 'Requiere prueba comercial.'


def test_evaluation_year_guard_and_foreign_comparable_fact_ids():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'test.db') as db:
        scope, facts = fixture(db)
        data = candidate(scope, facts)
        data['verdict'] = f"Desde 2024 tiene 10 clientes [f{facts[0]['id']}]."
        data['comparables'][0]['fact_ids'] = [facts[1]['id']]
        flags = evaluation.guard_evaluation(data, facts, scope, [], [])
        assert any(isinstance(v, dict) and '2024' in v.get('unsupported_years', []) for v in flags.values())
        assert data['comparables'][0]['fact_ids'] == []
        assert 'comparable_ids_' + scope[0]['name'] in flags


def test_naming_a_company_keeps_comparables_found_without_the_name():
    from unittest.mock import patch
    import atlas.evaluate as ev
    supplier, peer = {'id': 1, 'name': 'Unitree'}, {'id': 2, 'name': 'Gecko Robotics'}
    calls = []
    def scope(db, text):
        calls.append(text)
        return [supplier] if 'Unitree' in text else [peer]
    with patch.object(ev, 'resolve_scope', scope), patch.object(ev, 'evidence_pack', lambda db, s: ([], '')), \
            patch.object(ev, 'rank', lambda *a: []), patch.object(ev, 'entries', lambda db: []), patch.object(ev, 'rows', lambda *a: []):
        result = ev.retrieve(None, 'Inspección con un robot de Unitree')
    assert [e['name'] for e in result[0]] == ['Unitree', 'Gecko Robotics']
    assert 'Unitree' not in calls[1]

