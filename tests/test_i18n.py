"""Offline translation checks and a bilingual Streamlit page matrix."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from atlas import i18n
from atlas.store import connect, import_legacy

ROOT = Path(__file__).resolve().parents[1]
PAGES = ['Inicio', 'Encargos', 'Radar', 'Panorama', 'Informe', 'Evaluar idea', 'Personas',
         'Mapa', 'Empresa', 'Comparar', 'Rejilla', 'Preguntar', 'Trabajos', 'Revisión',
         'Métodos', 'Simulador', 'Rentabilidad']


def test_language_default_toggle_and_query_override():
    with patch.object(i18n.st, 'session_state', {}):
        assert i18n.language() == 'en'
        assert i18n.t('Inicio') == 'Home'
        i18n.st.session_state['lang'] = 'es'
        assert i18n.t('Inicio') == 'Inicio'
    from streamlit.testing.v1 import AppTest
    import atlas.store as store
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'atlas.db'
        with connect(path) as db:
            import_legacy(db)
        with patch('atlas.reproduce.bootstrap'), patch.object(store, 'connect', lambda: connect(path)):
            at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()
            assert not at.exception, at.exception
            assert at.session_state['lang'] == 'en'
            assert at.sidebar.radio[0].options[0] == 'Home'
            at.sidebar.radio[0].set_value('Empresa').run()
            at.sidebar.selectbox(key='lang').set_value('es').run()
            assert not at.exception, at.exception
            assert at.sidebar.radio[0].value == 'Empresa'
            assert at.sidebar.radio[0].options[0] == 'Inicio'
            assert at.query_params['lang'] == ['es']
            fresh = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
            fresh.query_params['lang'] = 'es'
            fresh.run()
            assert fresh.session_state['lang'] == 'es'
            assert fresh.sidebar.radio[0].options[0] == 'Inicio'


def test_data_translation_hash_fallback_and_missing_file():
    with TemporaryDirectory() as tmp, patch.object(i18n.st, 'session_state', {'lang': 'en'}):
        path = Path(tmp) / 'translations_en.json'
        source = '  Texto de prueba  '
        digest = hashlib.sha1(source.strip().encode()).hexdigest()[:16]
        path.write_text(json.dumps({digest: 'Test text'}))
        with patch.object(i18n, 'DATA_PATH', path):
            assert i18n.tr_data(source) == 'Test text'
            assert i18n.tr_data('Unknown') == 'Unknown'
            assert i18n.tr_data(None) is None
            i18n.st.session_state['lang'] = 'es'
            assert i18n.tr_data(source) == source
            i18n.st.session_state['lang'] = 'en'
            path.unlink()
            assert i18n.tr_data(source) == source


def test_every_page_renders_in_both_languages():
    from streamlit.testing.v1 import AppTest
    import atlas.store as store
    from atlas.radar import import_cohort
    from atlas.pipeline import start, finish
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'atlas.db'
        with connect(path) as db:
            import_legacy(db)
            fixture = Path(tmp) / 'cohort.json'
            fixture.write_text(json.dumps({'cohort': {'key': 'test', 'name': 'Cohorte de prueba'},
                'entries': [{'name': 'Robot test', 'tagline': 'Descripción de prueba', 'layer': 'robot_completo'}]}))
            import_cohort(db, fixture)
            jid = start(db, 'ask', 'Test question', 'synthetic')
            finish(db, jid, {'answer': 'Test answer with no numeric claims.'})
        with patch('atlas.reproduce.bootstrap'), patch.object(store, 'connect', lambda: connect(path)):
            for lang in ('en', 'es'):
                at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
                at.query_params['lang'] = lang
                at.run()
                assert not at.exception, (lang, at.exception)
                for page in PAGES:
                    at.sidebar.radio[0].set_value(page).run()
                    assert not at.exception, (lang, page, [x.message for x in at.exception])
                assert at.sidebar.radio[0].options[0] == ('Home' if lang == 'en' else 'Inicio')


def test_map_english_labels_and_verbatim_quotes():
    import re
    from atlas.export import export_map
    from atlas.store import entity, add_fact
    quote = 'Una cita original'
    url = 'https://example.test/spanish'
    key = hashlib.sha1(quote.encode()).hexdigest()[:16]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'translations.json'
        path.write_text(json.dumps({key: 'This quotation must never appear'}))
        with patch.object(i18n, 'DATA_PATH', path), connect(Path(tmp) / 'atlas.db') as db:
            eid = entity(db, 'Test company', kind='company', segment='cuadrupedos')
            add_fact(db, {'field': 'employees', 'value': 2, 'quote': quote, 'url': url},
                     eid, verification='verified')
            html = export_map(db, Path(tmp) / 'map.html').read_text()
            assert '<html lang="en">' in html and 'Search nodes' in html
            payload = json.loads(re.search(r'const DATA = (\{.*?\});\nconst OUTCOME_FILL', html, re.S).group(1))
            fact = next(n for n in payload['nodes'] if n['id'] == 'Test company')['facts'][0]
            assert fact['quote'] == quote and fact['url'] == url
            assert 'This quotation must never appear' not in html
            spanish = export_map(db, Path(tmp) / 'map_es.html', lang='es').read_text()
            assert '<html lang="es">' in spanish and 'Buscar nodo' in spanish


def test_ui_quotes_bypass_data_overlay():
    from streamlit.testing.v1 import AppTest
    import atlas.store as store
    from atlas.store import entity, add_fact
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'atlas.db'
        overlay = Path(tmp) / 'overlay.json'
        quote, claim = 'Cita intacta', 'Afirmación traducible'
        overlay.write_text(json.dumps({hashlib.sha1(quote.encode()).hexdigest()[:16]: 'Wrong quote',
                                       hashlib.sha1(claim.encode()).hexdigest()[:16]: 'Translated claim'}))
        with connect(path) as db:
            eid = entity(db, 'Test company', kind='company', segment='cuadrupedos')
            add_fact(db, {'field': 'employees', 'value': 2, 'layer': 'empresa', 'claim': claim, 'quote': quote,
                          'url': 'https://example.test/source'}, eid, verification='verified')
        with patch('atlas.reproduce.bootstrap'), patch.object(store, 'connect', lambda: connect(path)), \
                patch.object(i18n, 'DATA_PATH', overlay):
            at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
            at.query_params['atlas_page'] = 'Empresa'
            at.run()
            assert not at.exception, at.exception
            rendered = '\n'.join(m.value for m in [*at.markdown, *at.caption])
            assert quote in rendered and 'Translated claim' in rendered
            assert 'Wrong quote' not in rendered


def test_model_language_instructions_keep_schema_values():
    prompt = 'Responde en español. Enum: pasa, parcial, no pasa, sin base.'
    english = i18n.model_language(prompt, 'en')
    assert 'in English' in english and 'en español' not in english
    assert 'pasa, parcial, no pasa, sin base' in english
    assert 'en español' in i18n.model_language(prompt, 'es')


def test_language_reaches_ask_analysis_and_evaluation_models():
    from atlas.pipeline import ask
    from atlas.analysis import analyze
    from atlas.evaluate import evaluate
    class PromptCaptured(Exception):
        pass
    with TemporaryDirectory() as tmp, connect(Path(tmp) / 'atlas.db') as db:
        import_legacy(db)
        for lang in ('en', 'es'):
            captured = []
            def model(prompt):
                captured.append(prompt)
                return 'No evidence to answer.'
            ask(db, 'Test question', model=model, lang=lang)
            def writer(prompt, schema):
                captured.append(prompt)
                raise PromptCaptured()
            for action in (analyze, evaluate):
                try:
                    action(db, 'Unitree', writer=writer, output_dir=tmp, lang=lang)
                except PromptCaptured:
                    pass
                else:
                    raise AssertionError('Model writer was not called')
            assert len(captured) == 3
            for prompt in captured:
                assert ('Write all free-text answers in English.' if lang == 'en' else
                        'Escribe todas las respuestas de texto libre en español.') in prompt
