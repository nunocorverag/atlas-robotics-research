import json
from pathlib import Path
from tempfile import TemporaryDirectory
from atlas.store import connect,import_legacy,import_batch,key,ROOT
from atlas.verify import normalize,number_in_quote,quote_matches,unsupported_numbers,verify_item
from atlas.export import export_map
import atlas.pipeline as pipeline
import atlas.store as store
import atlas.analysis as analysis
from atlas.embeddings import embed, rank
from atlas.verify import recheck
from atlas.models import _extract_json
import sqlite3
from unittest.mock import patch

def test_import_and_idempotency():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp)/'db.sqlite') as db:
            assert import_legacy(db)==37
            import_legacy(db)
            assert db.execute('SELECT COUNT(*) FROM entities').fetchone()[0]==37
            batch={'batch':'sample','companies':[{'name':'Anybotics','aliases':['ANYbotics AG'],'segment':'quadrupeds','facts':[{'field':'capital_raised_musd','value':50,'url':'https://example.com','quote':'raises $50 million'}]}]}
            import_batch(db,batch);import_batch(db,batch)
            assert db.execute('SELECT COUNT(*) FROM facts WHERE url=?',('https://example.com',)).fetchone()[0]==1

def test_verifier():
    assert normalize('1,600 robots')=='1600 robots'
    assert quote_matches('50 million robots','The company sold 50 million robots.')
    assert number_in_quote(50,'raises $50 million')
    assert verify_item({'url':'https://example.com','quote':'50 million','value':50},lambda u:'raised 50 million')=='verified'
    assert verify_item({'url':'https://example.com','quote':'40 million','value':50},lambda u:'raised 40 million')=='number_not_in_quote'
    assert verify_item({'url':'https://example.com','quote':'50 million','value':50},lambda u:'raised 12 million')=='quote_not_found'

def test_number_guard():
    facts=[{'id':3,'value':'50'}]
    assert unsupported_numbers('50 millones [f3]',facts)==['50 millones']
    assert unsupported_numbers('50 [f3]',facts)==[]
    assert unsupported_numbers('51 [f3]',facts)==['51']
    assert unsupported_numbers('12 meses [f3]', [{'id': 3, 'value': 50, 'quote': 'contrato de doce meses'}]) == []

def test_grouped_citations_are_not_figures():
    facts = [{'id': 153, 'value': '50'}, {'id': 158, 'value': '80'}]
    assert unsupported_numbers('50 y 80 [f153, f158]. Perfil [e210].', facts) == []
    assert unsupported_numbers('51 [f153, f158]', facts) == ['51']
    assert unsupported_numbers('[f153, f158, f161] y [f209, f210]', []) == []
    assert unsupported_numbers('153 robots [f153, f158]', facts) == ['153']

def test_research_schemas_are_strict():
    def check(schema):
        if schema.get('type') == 'object':
            assert schema.get('additionalProperties') is False
            assert set(schema['required']) == set(schema['properties'])
            assert schema['properties']
            for child in schema['properties'].values():
                check(child)
        if schema.get('type') == 'array':
            check(schema['items'])
    check(pipeline.PLAN_SCHEMA)
    check(pipeline.BATCH_SCHEMA)
    check(analysis.ANALYSIS_SCHEMA)


def test_v3_migration_and_q4_import():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'old.db'
        with sqlite3.connect(path) as raw:
            raw.execute('CREATE TABLE grid(entity_id INTEGER PRIMARY KEY,q1_time TEXT,q2_repeat_sale TEXT,q3_substitute TEXT,verdict TEXT,origin TEXT,review TEXT)')
        with connect(path) as db:
            cols = {x['name'] for x in db.execute('PRAGMA table_info(grid)')}
            assert {'q4_margin', 'verdict_class'} <= cols
            assert db.execute("SELECT name FROM sqlite_master WHERE name='embeddings'").fetchone()
            import_batch(db, {'companies': [{'name': 'Margin Robot', 'segment': 'quadrupeds',
                                             'grid': {'q4_margin': 'no_data', 'verdict': 'No pasa la rejilla'}}]})
            row = db.execute('SELECT * FROM grid').fetchone()
            assert row['q4_margin'] == 'no_data'
            assert analysis.verdict_class(row['verdict']) == 'fail'


def test_analysis_guards_sources_and_scope():
    facts = [{'id': 3, 'value': '50', 'unit': None, 'quote': '50 robots', 'url': 'https://example.org/a',
              'publisher': 'Ejemplo', 'claim': '50 robots', 'published': '2026', 'layer': 'company', 'name': 'A'},
             {'id': 4, 'value': '4', 'url': 'week_02/semana_2.md', 'layer': 'research_notes', 'name': 'A'}]
    assert analysis.guard_text('51 robots [f3]', facts)['unsupported_numbers'] == ['51']
    assert analysis.guard_text('50 robots [f999]', facts)['missing_ids'] == [999]
    assert analysis.guard_text('Texto \u2014 largo', facts)['dash']
    entries, caveat = analysis.sources(facts + [facts[0]], {3, 4})
    assert len(entries) == 2 and 'Notas de investigación internas' in entries[1] and 'empresa' in caveat
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            import_batch(db, {'companies': [{'name': 'A', 'segment': 'quadrupeds'},
                                             {'name': 'B', 'segment': 'quadrupeds'},
                                             {'name': 'C', 'segment': 'humanoids'}]})
            assert [e['name'] for e in analysis.resolve_scope(db, 'Compare A y B', companies=['A', 'B'])] == ['A', 'B']
            assert [e['name'] for e in analysis.resolve_scope(db, 'quadrupeds')] == ['A', 'B']


def test_analysis_render_structure_and_validation():
    data = {'title': 'Cuadrúpedos', 'deck': 'El servicio paga la espera.',
            'opening': ['Primera lectura.', 'Segunda lectura.'],
            'parts': [{'heading': x, 'paragraphs': ['Sin dato suficiente.']} for x in ('Mercado', 'Casos', 'México')],
            'grid_rows': [{'company': 'A', 'time': 'no_data', 'repeat_sale': 'no_data',
                           'substitute': 'no_data', 'margin': 'no_data', 'verdict': 'no_data',
                           'verdict_class': 'insufficient'}],
            'lessons': [{'lesson': 'Falta medir el margen.', 'evidence': 'No hay dato verificado.'}],
            'missing': ['Margen por venta'], 'questions': ['¿Quién compra?'], 'cited_fact_ids': []}
    analysis.validate(data)
    markdown = analysis.render(data, [], {}, cited=False)
    assert markdown.startswith('Gustavo Alexander Nuño Corvera\n\n# Cuadrúpedos')
    assert all(x in markdown for x in ('## Parte 1. Mercado', '## Rejilla',
                                       '## Observaciones y conclusiones', '## Lo que todavía falta',
                                       '## Preguntas abiertas', '## Fuentes', '**Falta medir el margen.**'))
    assert analysis.guard_report(data, [], [{'name': 'A'}]) == {}
    data['grid_rows'][0]['company'] = 'Otra'
    assert 'grid_scope' in analysis.guard_report(data, [], [{'name': 'A'}])


def test_analyze_mocked_writer_exports_and_records_job():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            store.entity(db, 'Test Robot', segment='quadrupeds')
            def writer(prompt, schema):
                return {'title': 'Prueba', 'deck': 'Sin dato suficiente.',
                        'opening': ['Sin dato suficiente.', 'Falta evidencia verificable.'],
                        'parts': [{'heading': x, 'paragraphs': ['Sin dato suficiente.']}
                                  for x in ('Mercado', 'Casos', 'Lectura')],
                        'grid_rows': [{'company': 'Test Robot', 'time': 'no_data',
                                       'repeat_sale': 'no_data', 'substitute': 'no_data',
                                       'margin': 'no_data', 'verdict': 'no_data',
                                       'verdict_class': 'insufficient'}],
                        'lessons': [{'lesson': 'Falta evidencia.', 'evidence': 'No hay dato suficiente.'}],
                        'missing': ['Margen'], 'questions': ['¿Quién compra?'], 'cited_fact_ids': []}
            result = analysis.analyze(db, 'quadrupeds', writer=writer, output_dir=Path(tmp) / 'reports')
            assert Path(result['markdown']).is_file() and Path(result['cited_markdown']).is_file()
            assert db.execute("SELECT status FROM jobs WHERE kind='analysis'").fetchone()[0] == 'done'


def test_ollama_placeholders_use_grounded_fallback():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            eid = store.entity(db, 'Test Robot', segment='quadrupeds')
            store.add_fact(db, {'field': 'units_sold', 'value': 4, 'claim': 'Vendió 4 unidades',
                                'url': 'https://example.test', 'quote': 'Vendió 4 unidades', 'layer': 'company'},
                           eid, verification='verified')
            placeholder = {'title': 'insufficient', 'deck': 'insufficient', 'opening': ['insufficient', 'insufficient'],
                           'parts': [{'heading': 'insufficient', 'paragraphs': ['insufficient']} for _ in range(3)],
                           'grid_rows': [{'company': 'insufficient', 'time': 'insufficient', 'repeat_sale': 'insufficient',
                                          'substitute': 'insufficient', 'margin': 'insufficient', 'verdict': 'insufficient',
                                          'verdict_class': 'insufficient'}],
                           'lessons': [{'lesson': 'insufficient', 'evidence': 'insufficient'}],
                           'missing': ['insufficient'], 'questions': ['insufficient'], 'cited_fact_ids': []}
            with patch.object(analysis, 'structured_local', return_value=placeholder):
                result = analysis.analyze(db, 'quadrupeds', backend='ollama', output_dir=Path(tmp) / 'reports')
            text = Path(result['cited_markdown']).read_text()
            assert 'insufficient\n\n#' not in text
            assert 'Vendió 4 unidades [f' in text
            assert result['scope'] == ['Test Robot']


def test_model_json_with_trailing_text():
    assert _extract_json('{"title":"ok"}\nListo.') == {'title': 'ok'}


def test_embeddings_incremental_and_keyword_fallback():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            import_batch(db, {'companies': [{'name': 'Unitree', 'segment': 'quadrupeds'},
                                             {'name': 'Other', 'segment': 'humanoids'}]})
            fake = lambda texts, model: [[1.0, 0.0] if 'Unitree' in x else [0.0, 1.0] for x in texts]
            assert embed(db, embedder=fake) == 2
            assert embed(db, embedder=fake) == 0
            items = [dict(x) for x in db.execute('SELECT * FROM entities')]
            def down(texts, model): raise OSError('offline')
            assert rank(db, 'Unitree', items, 'entity', lambda x: x['name'], embedder=down)[0]['name'] == 'Unitree'


def test_recheck_preserves_visible_fact_on_fetch_failure():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            eid = store.entity(db, 'Freshness Robot', segment='quadrupeds')
            fid = store.add_fact(db, {'field': 'units_sold', 'value': 4, 'url': 'https://example.test', 'quote': '4 robots'},
                                 eid, verification='verified')
            db.execute("UPDATE facts SET verified_at='2020-01-01' WHERE id=?", (fid,))
            assert recheck(db, fetcher=lambda url: (_ for _ in ()).throw(OSError('down'))) == 1
            row = db.execute('SELECT verification,fetch_failed_at FROM facts WHERE id=?', (fid,)).fetchone()
            assert row['verification'] == 'verified' and row['fetch_failed_at']

def test_strict_batch_with_unknown_values_imports():
    def empty(schema):
        kind = schema['type']
        if isinstance(kind, list):
            return None if 'null' in kind else 1
        if kind == 'object':
            return {key: empty(value) for key, value in schema['properties'].items()}
        if kind == 'array':
            return []
        return 'example'
    batch = empty(pipeline.BATCH_SCHEMA)
    company = empty(pipeline.BATCH_SCHEMA['properties']['companies']['items'])
    company['name'] = 'Schema test robotics'
    batch['companies'] = [company]
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            assert import_batch(db, batch) == 1
            assert db.execute('SELECT founded_year FROM entities').fetchone()[0] is None

def test_export_names():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp)/'db.sqlite') as db:
            import_legacy(db)
            path=export_map(db,Path(tmp)/'map.html')
            html=path.read_text()
            assert '<!doctype html>' in html
            assert all(x['name'] in html for x in json.loads((ROOT/'data/cases.json').read_text()))

def test_backend_mock():
    class MockBackend:
        def run(self,prompt,schema):
            if 'planear' in prompt:return {'segment':'quadrupeds','entities':['Example Robotics'],'questions':['Quién paga']}
            return {'companies':[{'name':'Example Robotics','segment':'quadrupeds','facts':[]}]}
    with TemporaryDirectory() as tmp:
        original_root=pipeline.ROOT
        pipeline.ROOT=Path(tmp)
        (Path(tmp)/'research_inbox/jobs').mkdir(parents=True)
        (Path(tmp)/'research_inbox/SCHEMA.md').write_text('JSON schema example')
        with connect(Path(tmp)/'db.sqlite') as db:
            result=pipeline.research(db,'Example Robotics',backend_obj=MockBackend(),model=lambda prompt:'no_data')
            assert result['has_evidence'] is False
            assert 'No hay evidencia' in result['summary']
        pipeline.ROOT=original_root


def test_entity_keys_merge():
    assert key('Unitree Robotics')==key('Unitree')==key('unitree')
    assert key('Boston Dynamics (Spot)')==key('Boston Dynamics')
    assert key('Robust AI')!=key('Robust')
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp)/'db.sqlite') as db:
            import_legacy(db)
            import_batch(db,{'companies':[{'name':'Unitree Robotics','segment':'quadrupeds','facts':[]}],
                             'voices':[{'entity':'Unitree (respuesta oficial)','layer':'company','claim':'x','url':'https://a','quote':'q'},
                                       {'entity':'Analistas de mercado','layer':'analyst','claim':'y','url':'https://b','quote':'q'}]})
            assert db.execute("SELECT COUNT(*) FROM entities WHERE name LIKE 'Unitree%'").fetchone()[0]==1
            assert db.execute("SELECT segment FROM entities WHERE name='Unitree'").fetchone()[0]=='quadrupeds'
            assert db.execute("SELECT COUNT(*) FROM entities WHERE name LIKE 'Analistas%'").fetchone()[0]==0
            assert db.execute("SELECT COUNT(*) FROM voices WHERE entity_id IS NULL AND segment='quadrupeds'").fetchone()[0]==1

def test_amounts_in_many_formats():
    cases=[(2010,'annual revenue reached 2.01 billion yuan','MCNY'),(337,'3.37亿元','MCNY'),(28.684,'2868.4万元','MCNY'),
           (1000000,'over one million inspections',None),(8,'Eight global leaders',None),(1250,'valued at $1.25B','MUSD'),
           (-790,'a net loss of 790 million yuan','MCNY'),(15000,'the 15,000th unit',None),
           (2500000,'invirtió aproximadamente 2 millones y medio de pesos',None),(1000000000,'una inversión cercana a mil millones de pesos',None)]
    for value,quote,unit in cases: assert number_in_quote(value,quote,unit),(value,quote)
    assert not number_in_quote(2001, '2.01 billion yuan', 'MCNY')
    assert number_in_quote(4202, '4.202 billion yuan', 'MCNY')
    assert not number_in_quote(1699,'revenue of 1.708 billion yuan','MCNY')
    assert not number_in_quote(110,'Valued at $100 Million','MUSD')

def test_blocked_and_gzip_pages():
    import gzip
    from atlas.verify import _blocked,_decode
    assert _blocked('<title>Just a moment...</title>')
    assert not _blocked('x'*5000)
    assert _decode(gzip.compress('hola 50 million'.encode()),None)=='hola 50 million'

def test_derived_and_number_on_page():
    page='<p>LIG Nex1 took 60% of Ghost, valued at $400 million. Base price: 600,000 pesos.</p>'
    assert verify_item({'url':'https://x','quote':'took 60% of Ghost, valued at $400 million','value':240,'unit':'MUSD','derivation':'60% de 400'},lambda u:page)=='derived'
    assert verify_item({'url':'https://x','quote':'Precio base: 600 mil pesos','value':600000,'unit':'MXN'},lambda u:page)=='number_on_page'


def test_summary_and_followups_keep_their_scope():
    from atlas.context import scoped_facts, job_chain
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            root = pipeline.start(db, 'research', 'Vision research', 'mock')
            vision = {'name': 'Vision example', 'segment': 'computer vision', 'facts': [
                {'field': 'price', 'value': 50, 'quote': '50 dollars', 'url': 'https://vision.test'}]}
            import_batch(db, {'companies': [vision]}, root)
            import_batch(db, {'companies': [{'name': 'Unrelated dog', 'segment': 'quadrupeds',
                                             'facts': [{'field': 'price', 'value': 75}]}]}, 'other')
            db.execute("UPDATE facts SET verification='verified'")
            db.commit()
            fid = scoped_facts(db, job_id=root)[0]['id']
            prompts = []

            def model(prompt):
                prompts.append(prompt)
                assert 'Unrelated dog' not in prompt
                assert 'Vision example' in prompt
                return f'El precio es 50 dólares [f{fid}].'

            summary = pipeline.synthesize(db, 'computer vision', model, job_id=root)
            assert summary['unsupported_numbers'] == []
            assert summary['fact_ids'] == [fid]
            assert db.execute("SELECT COUNT(*) FROM segment_summaries WHERE origin='sintesis'").fetchone()[0] == 0
            pipeline.finish(db, root, {'plan': {'segment': 'computer vision'}, **summary})
            result = pipeline.ask(db, '¿Y cuánto cuesta?', model=model, parent_job_id=root)
            child = result['job']
            assert [j['id'] for j in job_chain(db, child)] == [root, child]
            assert [f['id'] for f in scoped_facts(db, job_id=child)] == [fid]
            assert 'Vision research' in prompts[-1]
            assert pipeline.relevant(db, 'nonexistenttopic') == []
            assert [f['id'] for f in pipeline.relevant(db, 'computer vision')] == [fid]
            refreshed = pipeline.refresh_job_summary(db, root, model)
            assert refreshed['summary_version'] == 2
            assert db.execute('SELECT COUNT(*) FROM summary_versions WHERE job_id=?', (root,)).fetchone()[0] >= 2


def test_reused_facts_belong_to_new_job_and_failed_evidence_stays_out():
    from atlas.context import scoped_facts
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            batch = {'companies': [{'name': 'Vision', 'segment': 'computer vision', 'facts': [
                {'field': 'price', 'value': 50, 'url': 'https://example.test'},
                {'field': 'revenue', 'value': 99, 'url': 'https://example.test'}]}]}
            import_batch(db, batch, 'older_batch')
            db.execute("UPDATE facts SET verification='verified' WHERE field='price'")
            jid = pipeline.start(db, 'research', 'Repeat', 'mock')
            import_batch(db, batch, jid)
            facts = scoped_facts(db, job_id=jid)
            assert len(facts) == 1
            assert facts[0]['origin'] == 'older_batch'
            db.execute("UPDATE facts SET review='rejected'")
            assert scoped_facts(db, job_id=jid) == []


def test_invalid_summary_does_not_replace_panorama():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp) / 'db.sqlite') as db:
            import_batch(db, {'companies': [{'name': 'Vision', 'segment': 'computer vision',
                                             'facts': [{'field': 'price', 'value': 50}]}]})
            db.execute("UPDATE facts SET verification='verified'")
            db.execute("INSERT INTO segment_summaries VALUES('computer vision','Previous summary','sintesis')")
            result = pipeline.synthesize(db, 'computer vision', lambda _: '999 dollars [f9999]')
            assert result['unsupported_citations'] == [9999]
            assert db.execute("SELECT summary FROM segment_summaries WHERE origin='sintesis'").fetchone()[0] == 'Previous summary'


def test_web_continuation_receives_history_and_records_parent():
    from unittest.mock import patch
    class Backend:
        def run(self, prompt, schema):
            assert 'Previous investigation' in prompt
            if schema is pipeline.PLAN_SCHEMA:
                return {'segment': 'computer vision', 'entities': ['Vision'], 'questions': []}
            return {'companies': [{'name': 'Vision', 'segment': 'computer vision', 'facts': []}]}
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'research_inbox').mkdir()
        (root / 'research_inbox/SCHEMA.md').write_text('Example schema')
        with connect(root / 'db.sqlite') as db, patch.object(pipeline, 'ROOT', root), patch.object(pipeline, 'verify'):
            parent = pipeline.start(db, 'research', 'Previous investigation', 'mock')
            pipeline.finish(db, parent, {'summary': 'Prior conclusion'})
            result = pipeline.research(db, 'Expand the clients', backend_obj=Backend(), parent_job_id=parent)
            child = result['job']
            assert db.execute('SELECT parent_job_id FROM jobs WHERE id=?', (child,)).fetchone()[0] == parent
            saved = json.loads((root / f'research_inbox/jobs/{child}.json').read_text())
            assert saved['parent_job_id'] == parent


def test_map_contains_no_other_tools():
    from atlas.map_template import TEMPLATE
    assert 'viewSim' not in TEMPLATE
    assert 'viewUr' not in TEMPLATE
    assert 'Simulator' not in TEMPLATE
    assert 'Profitability' not in TEMPLATE
    assert 'id="map"' in TEMPLATE


def test_literal_verification_rejects_changed_digits_and_wrong_scale():
    page = 'The company reported annual revenue of 100 million dollars last year.'
    item = {'url': 'https://test', 'quote': page.replace('100', '900'), 'value': 900, 'unit': 'MUSD'}
    assert verify_item(item, lambda _: page) == 'quote_not_found'
    assert not quote_matches('50 robots', '150 robots')
    assert not number_in_quote(50, '50 robots', 'MUSD')
    assert not number_in_quote(50, '$50 billion', 'MUSD')
    assert unsupported_numbers('50 billion [f1]', [{'id': 1, 'value': 50, 'unit': 'MUSD', 'quote': '$50 million'}])
    assert verify_item({'url': 'invented.md', 'quote': '50', 'value': 50}) == 'unverified'


def test_review_cannot_publish_weak_or_rejected_sources():
    from atlas.store import VISIBLE
    from atlas.pipeline import report
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'db') as db:
        import_batch(db, {'companies': [{'name': 'Test', 'segment': 'computer vision', 'facts': [
            {'field': 'price', 'value': n} for n in range(4)]}], 'voices': [
            {'entity': 'Test', 'claim': 'REJECTED VOICE', 'url': 'https://test', 'quote': 'bad'}]})
        for fid, status in enumerate(('verified', 'number_on_page', 'derived', 'quote_not_found'), 1):
            db.execute("UPDATE facts SET verification=?,review='approved' WHERE id=?", (status, fid))
        assert db.execute(f'SELECT count(*) FROM facts WHERE {VISIBLE}').fetchone()[0] == 1
        db.execute("UPDATE voices SET verification='verified',review='rejected'")
        assert 'REJECTED VOICE' not in report(db, 'computer vision')


def test_bad_refresh_preserves_reading_and_records_attempt():
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'db') as db:
        jid = pipeline.start(db, 'research', 'Vision', 'mock')
        import_batch(db, {'companies': [{'name': 'Vision', 'segment': 'computer vision',
                                         'facts': [{'field': 'price', 'value': 50}]}]}, jid)
        db.execute("UPDATE facts SET verification='verified'")
        previous = {'summary': 'Reviewed reading [f1]', 'summary_version': 2}
        pipeline.finish(db, jid, previous)
        result = pipeline.refresh_job_summary(db, jid, lambda _: 'Unsupported 999 [f999]')
        assert result['preserved_previous']
        assert json.loads(db.execute('SELECT result_json FROM jobs WHERE id=?', (jid,)).fetchone()[0]) == previous
        assert db.execute('SELECT count(*) FROM summary_versions').fetchone()[0] >= 2
        uncited = pipeline.synthesize(db, 'computer vision', lambda _: 'Everyone is profitable.')
        assert uncited['missing_citations']
        assert not db.execute('SELECT 1 FROM segment_summaries WHERE origin=?', ('sintesis',)).fetchone()


def test_research_with_all_companies_failed_is_failed():
    from unittest.mock import patch
    class Backend:
        def run(self, prompt, schema):
            if schema is pipeline.PLAN_SCHEMA:
                return {'segment': 'computer vision', 'entities': ['Example'], 'questions': []}
            raise RuntimeError('quota exhausted')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'research_inbox').mkdir()
        (root / 'research_inbox/SCHEMA.md').write_text('schema')
        with connect(root / 'db') as db, patch.object(pipeline, 'ROOT', root):
            try:
                pipeline.research(db, 'Vision', backend_obj=Backend())
                assert False, 'All failures must not look successful'
            except RuntimeError as exc:
                assert 'Fallaron todas' in str(exc)
            assert db.execute('SELECT status FROM jobs').fetchone()[0] == 'failed'


def test_verification_job_scope_and_fresh_cache():
    from atlas.verify import verify, fetch
    from unittest.mock import patch
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'db') as db:
        jid = pipeline.start(db, 'research', 'Vision', 'mock')
        for origin, name in ((jid, 'Vision'), ('other', 'Dog')):
            import_batch(db, {'companies': [{'name': name, 'facts': [
                {'field': 'price', 'value': 50, 'quote': '50 dollars', 'url': 'https://test'}]}]}, origin)
        assert verify(db, job_id=jid, fetcher=lambda _: '50 dollars') == 1
        assert db.execute("SELECT verification FROM facts WHERE origin='other'").fetchone()[0] == 'unverified'
        with patch('atlas.verify._get', side_effect=['old text', 'new text']) as get:
            cache = Path(tmp) / 'cache'
            assert fetch('https://test', cache=cache) == 'old text'
            assert fetch('https://test', cache=cache) == 'old text'
            assert fetch('https://test', cache=cache, refresh=True) == 'new text'
            assert get.call_count == 2


def _ui_people_fixture(db):
    from atlas.store import entity, add_fact
    person = entity(db, 'Ana Vega', kind='person', role='Fundadora', affiliation='Robótica Norte',
                    bio='Investiga robots de inspección.', influence='Conecta investigación e industria.')
    event = entity(db, 'IROS 2026 Start-ups and Entrepreneurship', kind='event')
    company = entity(db, 'Robótica Norte', kind='company', segment='quadrupeds', outcome='open')
    db.execute('INSERT INTO relations VALUES(?,?,?,NULL)', (person, 'panelist_at', event))
    db.execute('INSERT INTO relations VALUES(?,?,?,NULL)', (person, 'cofounded', company))
    good = add_fact(db, {'field': 'h_index', 'value': 24, 'url': 'https://example.test/ana',
                         'quote': 'h-index 24', 'unit': None}, person, verification='verified')
    bad = add_fact(db, {'field': 'citations', 'value': 999, 'url': 'https://example.test/bad',
                        'quote': 'unsupported'}, person, verification='quote_not_found')
    db.commit()
    return person, event, company, good, bad


def test_ui_field_labels_and_units():
    from atlas.interface import field_label, unit_label
    assert field_label('humanoid_revenue_share_pct') == 'Humanoid share of revenue'
    assert field_label('ipo_raise_musd') == 'Capital raised at IPO'
    assert field_label('net_loss_mkrw_2025') == 'Net loss'
    assert field_label('gov_funding_musd') == 'Public funding'
    assert unit_label('MUSD') == 'million dollars'
    assert unit_label('MCNY') == 'million yuan'
    assert unit_label('MKRW') == 'million won'
    assert unit_label('MEUR') == 'million euros'
    assert unit_label('MXN') == 'Mexican pesos'
    assert unit_label('pct') == '%'


def test_findings_do_not_publish_unverified_figures():
    from atlas.ui.views import finding_supported
    facts = [{'value': '528400', 'as_of': '2025'}, {'value': '440500', 'as_of': '2024'}]
    assert finding_supported('Perdió 528.4 mil millones en 2025.', facts)
    assert not finding_supported('Perdió 255.1 en 2022 y 528.4 en 2025.', facts)


def test_map_exports_people_events_and_visible_facts():
    import re
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'db.sqlite') as db:
        import_legacy(db)
        person, event, company, good, bad = _ui_people_fixture(db)
        html = export_map(db, Path(tmp) / 'map.html').read_text()
        payload = json.loads(re.search(r'const DATA = (\{.*?\});\nconst OUTCOME_FILL', html, re.S).group(1))
        nodes = {n['id']: n for n in payload['nodes']}
        assert nodes['Ana Vega']['kind'] == 'person'
        assert nodes['IROS 2026 Start-ups and Entrepreneurship']['kind'] == 'event'
        assert nodes['Ana Vega']['role'] == 'Fundadora'
        assert {f['id'] for f in nodes['Ana Vega']['facts']} == {good}
        assert payload['panel_event'] == 'IROS 2026 Start-ups and Entrepreneurship'
        assert any(l['source'] == 'Ana Vega' and l['target'] == 'Robótica Norte' for l in payload['links'])
        assert any(l['source'] == 'Ana Vega' and l['target'] == payload['panel_event'] for l in payload['links'])


def test_inicio_and_personas_render_with_fixture():
    from unittest.mock import patch
    from streamlit.testing.v1 import AppTest
    import atlas.store as store
    root = Path(__file__).resolve().parents[1]
    real_connect = store.connect
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'atlas.db'
        with real_connect(path) as db:
            import_legacy(db)
            _ui_people_fixture(db)
        with patch('atlas.reproduce.bootstrap'), patch.object(store, 'connect', lambda: real_connect(path)):
            at = AppTest.from_file(str(root / 'app.py'), default_timeout=30).run()
            assert not at.exception, at.exception
            assert at.sidebar.radio[0].value == 'Home'
            assert any('Who pays and who waits' in x.value for x in at.title)
            assert any(b.label == 'Explore people →' for b in at.button)
            at.sidebar.radio[0].set_value('People').run()
            assert not at.exception, at.exception
            assert any('Ana Vega' in x.value for x in at.markdown)
            assert 'IROS 2026 Start-ups and Entrepreneurship' in at.selectbox[0].options
            next(b for b in at.button if b.key and b.key.startswith('person_')).click().run()
            assert not at.exception, at.exception
            assert any('Investiga robots de inspección.' in x.value for x in at.markdown)
            assert any('h-index' in x.label for x in at.expander)
            assert any('Failed verification' in x.label for x in at.expander)


def test_relation_target_can_become_person():
    with TemporaryDirectory() as tmp:
        with connect(Path(tmp)/'db.sqlite') as db:
            import_batch(db,{'companies':[{'name':'Robo Co','segment':'humanoids','relations':[{'type':'cofounded_by','target':'Ana Prueba'}]}],
                             'people':[{'name':'Ana Prueba','role':'CEO','relations':[]}]})
            assert db.execute("SELECT kind FROM entities WHERE name='Ana Prueba'").fetchone()[0]=='person'
            assert db.execute("SELECT kind FROM entities WHERE name='Robo Co'").fetchone()[0] in (None,'company')


def test_schema_text_fields_are_free_text():
    """Only verdict_class may be an enum; a shared TEXT dict once leaked the enum into every field."""
    from atlas.schemas import ANALYSIS_SCHEMA, BATCH_SCHEMA, TEXT
    assert 'enum' not in TEXT
    assert 'enum' not in ANALYSIS_SCHEMA['properties']['title']
    assert 'enum' not in ANALYSIS_SCHEMA['properties']['grid_rows']['items']['properties']['time']
    assert ANALYSIS_SCHEMA['properties']['grid_rows']['items']['properties']['verdict_class']['enum'][0] == 'pass'
    assert 'enum' not in BATCH_SCHEMA['properties']['companies']['items']['properties']['name']


def test_years_must_come_from_the_cited_source():
    from atlas.analysis import unsupported_years
    facts=[{'id':7,'quote':'domina el 70% del mercado mundial','as_of':'2026','published':'2026-05'}]
    assert unsupported_years('Domina 70% del mercado y es rentable desde 2020 [f7].', facts)==['2020']
    assert unsupported_years('En 2026 domina 70% del mercado [f7].', facts)==[]
    assert unsupported_years('Fundada en 2016, sin cita.', facts)==[]


def test_review_findings_round_two():
    from atlas.verify import unsupported_numbers
    from atlas.analysis import verdict_class, sources
    facts=[{'id':1,'value':'50','unit':'robots','quote':'sold 50 robots'}]
    assert unsupported_numbers('Vendió 2,000 robots [f1].', facts)==['2,000']
    assert unsupported_numbers('Vendió 2000 unidades [f1].', facts)==['2000']
    assert unsupported_numbers('En 2025 vendió 50 robots [f1].', facts)==[]
    assert verdict_class('No pasa: no hay base de clientes que repitan.')=='fail'
    assert verdict_class('null: no hay base suficiente')=='insufficient'
    v7=[{'id':i,'url':f'https://www.v7labs.com/{p}','publisher':'V7','layer':'company'} for i,p in ((1,'go'),(2,'pricing'),(3,'docs'))]
    entries,_=sources(v7,{1,2,3})
    assert len(entries)==3
    entries,_=sources([{'id':9,'url':'MAPA.md','layer':'research_notes'}],{9})
    assert entries[0] != '.' and 'MAPA' in entries[0]


def test_legacy_code_migration_is_idempotent():
    from atlas.codes import LEGACY_TO_CODE
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'legacy.db'
        db = connect(path)
        for old, new in LEGACY_TO_CODE['grid_columns'].items():
            db.execute(f'ALTER TABLE grid RENAME COLUMN {new} TO {old}')
        db.execute("INSERT INTO entities(id,name,segment,status) VALUES(1,'Migration fixture','humanoides','privada')")
        db.execute("INSERT INTO grid(entity_id,verdict_class,q1_plazo) VALUES(1,'sin base','Researcher prose')")
        db.commit()
        db.execute('PRAGMA user_version=0')  # a database written before the code version marker
        db.close()
        db = connect(path)
        assert db.execute('SELECT segment,status FROM entities').fetchone()[:] == ('humanoids', 'private')
        assert db.execute('SELECT verdict_class,q1_time FROM grid').fetchone()[:] == ('insufficient', 'Researcher prose')
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        db.close()
        before = path.read_bytes()
        connect(path).close()
        assert path.read_bytes() == before


def test_legacy_radar_constraints_and_snapshot_codes():
    from atlas.codes import LEGACY_TO_CODE
    from atlas.reproduce import restore
    import hashlib
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'legacy.db'
        db = connect(path)
        schema = db.execute("SELECT sql FROM sqlite_master WHERE name='radar_entries'").fetchone()[0]
        for old, code in LEGACY_TO_CODE['radar_layer'].items():
            schema = schema.replace(repr(code), repr(old))
        db.execute('DROP TABLE radar_entries')
        db.execute(schema)
        db.execute("INSERT INTO cohorts(id,key,name) VALUES(1,'legacy','Legacy')")
        legacy_layer = next(k for k,v in LEGACY_TO_CODE['radar_layer'].items() if v == 'full_robot')
        db.execute('INSERT INTO radar_entries(id,cohort_id,name,layer) VALUES(1,1,?,?)', ('Fixture',legacy_layer))
        db.commit()
        db.execute('PRAGMA user_version=0')  # a database written before the code version marker
        db.close()
        db = connect(path)
        assert db.execute('SELECT layer,layer_origin,status FROM radar_entries').fetchone()[:] == ('full_robot','list','new')
        db.execute("INSERT INTO radar_entries(cohort_id,name) VALUES(1,'Default fixture')")
        db.commit()
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        db.close()
        before = hashlib.sha256(path.read_bytes()).digest()
        connect(path).close()
        assert hashlib.sha256(path.read_bytes()).digest() == before
        restored = Path(temporary) / 'restored.db'
        restore(ROOT / 'data/atlas_export.json', restored)
        db = connect(restored)
        assert set(r[0] for r in db.execute('SELECT DISTINCT verdict_class FROM grid')) <= {'pass','partial','fail','insufficient'}
        db.close()
