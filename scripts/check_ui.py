"""Check all app pages and a persistent followup using an isolated database copy."""
import sys, sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest
from atlas.codes import to_code
from atlas.requests import ingest_chat
from atlas.radar import import_cohort
from atlas.evaluate import evaluate, fallback_evaluation
import atlas.store as store
import atlas.pipeline as pipeline
real_connect = store.connect
real_ask = pipeline.ask
with TemporaryDirectory() as tmp:
    path=Path(tmp)/'atlas.db'
    with sqlite3.connect(f"file:{store.DB}?mode=ro", uri=True) as src, sqlite3.connect(path) as dst:
        src.backup(dst)
    with real_connect(path) as fixture:
        person = store.entity(fixture, 'Perfil de prueba', kind='person', role='Investigadora',
                              affiliation='Universidad de prueba', bio='Estudia robots de inspección.',
                              influence='Colabora con empresas de robótica.')
        event = store.entity(fixture, 'IROS 2026 Panel de prueba', kind='event')
        company = store.entity(fixture, 'Empresa de prueba', kind='company', segment='quadrupeds')
        fixture.execute('INSERT OR IGNORE INTO relations VALUES(?,?,?,NULL)', (person, 'panelist_at', event))
        fixture.execute('INSERT OR IGNORE INTO relations VALUES(?,?,?,NULL)', (person, 'cofounded', company))
        store.add_fact(fixture, {'field': 'h_index', 'value': 20, 'url': 'https://example.test/profile',
                                 'quote': 'h-index 20'}, person, verification='verified')
        ingest_chat(fixture, ROOT / 'tests/fixtures/advisor_chat.txt', model=lambda p: 'Encargo de prueba')
        request_id = fixture.execute('SELECT MIN(id) FROM requests').fetchone()[0]
        request_company = store.entity(fixture, 'Programa de prueba', kind='actor')
        fixture.execute('INSERT OR IGNORE INTO request_entities VALUES(?,?)', (request_id, request_company))
        fixture.execute('INSERT OR IGNORE INTO leads(name,tagline,request_id) VALUES(?,?,?)',
                        ('Startup de prueba', 'Robots de prueba', request_id))
        # Navigation must use a synthetic job rather than private working history.
        job = pipeline.start(fixture, 'research', 'Synthetic vision study', 'synthetic')
        pipeline.finish(fixture, job, {
            'plan': {'segment': 'computer vision', 'entities': []},
            'summary': 'Synthetic study with no financial claims.',
        })
        radar_fixture = Path(tmp) / 'radar.json'
        radar_fixture.write_text(__import__('json').dumps({'cohort': {'key': 'ui_test', 'name': 'Cohorte de prueba'},
            'entries': [{'name': 'Empresa de prueba', 'tagline': 'Vende robots completos', 'layer': 'full_robot'},
                        {'name': 'Radar sin descripción', 'tagline': ''}]}))
        import_cohort(fixture, radar_fixture)
        fixture.commit()
        with patch('atlas.evaluate.shutil.which', return_value=None):
            evaluate(fixture, 'Empresa de prueba', writer=lambda p, s: fallback_evaluation(
                'Idea sintética de prueba', [], []), output_dir=tmp)
    def fake_ask(db, question, **kwargs):
        return real_ask(db, question, model=lambda p: 'No hay dato en la base para cerrar el retorno de inversión.', **kwargs)
    with patch.object(store,'connect',lambda:real_connect(path)), patch.object(pipeline,'ask',fake_ask):
        at=AppTest.from_file(str(ROOT / 'app.py'),default_timeout=30)
        at.query_params['lang'] = 'es'
        at.run()
        for label in at.sidebar.radio[0].options:
            page = to_code('page', label)
            at.sidebar.radio[0].set_value(page).run()
            assert not at.exception, (page,[(x.message) for x in at.exception])
            print('PASS',page)
        at.sidebar.radio[0].set_value('Radar').run()
        assert any(m.label == 'Entradas para investigar' for m in at.multiselect)
        with real_connect(path) as db:
            fixture_entry = db.execute("SELECT id FROM radar_entries WHERE name='Empresa de prueba'").fetchone()['id']
        next(s for s in at.selectbox if s.label == 'Corregir capa de').set_value(fixture_entry).run()
        next(s for s in at.selectbox if s.label == 'Capa corregida').set_value('software').run()
        next(b for b in at.button if b.label == 'Guardar revisión').click().run()
        assert not at.exception, at.exception
        with real_connect(path) as db:
            revised = db.execute("SELECT * FROM radar_entries WHERE name='Empresa de prueba'").fetchone()
            assert revised['layer'] == 'software' and revised['layer_origin'] == 'review'
        at.sidebar.radio[0].set_value('Evaluate idea').run()
        next(b for b in at.button if b.label == 'visión sobre cámaras ya instaladas').click().run()
        assert next(t for t in at.text_area if t.label == 'Idea en una frase').value == 'visión sobre cámaras ya instaladas'
        assert any(b.label == 'Descargar Markdown' for b in at.get('download_button'))
        assert not at.exception, at.exception
        at.sidebar.radio[0].set_value('Jobs').run()
        with real_connect(path) as db:
            evaluation_job = db.execute("SELECT id FROM jobs WHERE kind='evaluation' ORDER BY started DESC LIMIT 1").fetchone()[0]
        next(s for s in at.selectbox if s.label == 'Seleccionar trabajo').set_value(evaluation_job).run()
        next(b for b in at.button if b.label == 'Abrir evaluación y evidencia').click().run()
        assert at.sidebar.radio[0].value == 'Evaluate idea'
        assert not at.exception, at.exception
        print('PASS Radar layer revision, Evaluar idea examples, saved verdict, downloads and job navigation')
        at.sidebar.radio[0].set_value('Requests').run()
        next(b for b in at.button if b.key == 'request_' + str(request_id)).click().run()
        assert not at.exception, at.exception
        assert at.query_params['atlas_request'] == [str(request_id)]
        next(s for s in at.selectbox if s.label == 'Estado del encargo').set_value('answered').run()
        with patch('atlas.ui.requests.draft_reply', return_value='Profe, reviso las fuentes.'):
            next(b for b in at.button if b.label == 'Redactar respuesta').click().run()
        assert next(t for t in at.text_area if t.label == 'Borrador editable').value == 'Profe, reviso las fuentes.'
        next(t for t in at.text_area if t.label == 'Borrador editable').set_value('Gracias, profe.').run()
        assert not at.exception, at.exception
        with real_connect(path) as db:
            saved = db.execute('SELECT * FROM requests WHERE id=?', (request_id,)).fetchone()
            assert saved['status'] == 'answered' and saved['status_manual'] == 1
            assert saved['reply_draft'] == 'Gracias, profe.', dict(saved)
        next(b for b in at.button if b.key == f'request_entity_{request_id}_{request_company}').click().run()
        assert at.sidebar.radio[0].value == 'Company'
        assert not at.exception, at.exception
        assert at.query_params['atlas_company'] == ['Programa de prueba']
        print('PASS Encargos chat, status, draft, URL and entity navigation, isolated fixture')
        at.sidebar.radio[0].set_value('Report').run()
        assert any(b.label == 'Escribir análisis' for b in at.button)
        at.sidebar.radio[0].set_value('Grid').run()
        assert any(s.label == 'Clase de veredicto' for s in at.selectbox)
        assert any(s.label == 'Abrir respuestas de' for s in at.selectbox)
        at.sidebar.radio[0].set_value('Compare').run()
        assert any(s.label == 'Comparaciones frecuentes' for s in at.selectbox)
        print('PASS Informe, Rejilla matrix and Comparar controls')
        at.sidebar.radio[0].set_value('Home').run()
        assert any('Quién paga y quién espera' in title.value for title in at.title)
        at.sidebar.radio[0].set_value('People').run()
        assert any('Perfil de prueba' in item.value for item in at.markdown)
        assert 'IROS 2026 Panel de prueba' in at.selectbox[0].options
        next(b for b in at.button if b.key == 'person_' + str(person)).click().run()
        assert not at.exception, at.exception
        assert any('Estudia robots de inspección.' in item.value for item in at.markdown)
        next(b for b in at.button if b.key == 'person_company_' + str(company)).click().run()
        assert at.sidebar.radio[0].value == 'Company'
        print('PASS Inicio -> Personas -> perfil -> Empresa, isolated fixture')
        at.sidebar.radio[0].set_value('Overview').run()
        assert at.selectbox[0].value=='computer vision'
        next(b for b in at.button if b.label=='Abrir trabajo y continuar').click().run()
        assert at.sidebar.radio[0].value=='Jobs'
        assert len(at.selectbox[0].options) == len(set(at.selectbox[0].options)), 'Job labels must be distinct'
        parent=at.selectbox[0].value
        at.text_area[0].set_value('¿Y el retorno de inversión?')
        next(b for b in at.button if b.label=='Preguntar sobre este trabajo').click().run()
        assert not at.exception, at.exception
        child=at.selectbox[0].value
        assert child != parent
        with real_connect(path) as db:
            assert db.execute('SELECT parent_job_id FROM jobs WHERE id=?',(child,)).fetchone()[0]==parent
        assert any('No hay dato' in m.value for m in at.markdown)
        next(b for b in at.button if b.key=='ancestor_'+parent).click().run()
        assert at.selectbox[0].value==parent
        assert any(b.key=='child_'+child for b in at.button)
        print('PASS Panorama -> job -> followup -> parent, persisted in isolated database')
        # Landing-page navigation buttons must switch pages without touching the radio after it exists.
        for prefix, target in (('Ver segmento', 'Overview'), ('Explorar personas', 'People'), ('Abrir panorama', 'Overview')):
            nav = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
            nav.query_params['lang'] = 'es'
            nav.run()
            button = next((b for b in nav.button if b.label.startswith(prefix)), None)
            if button is None:
                continue
            button.click().run()
            assert not nav.exception, (prefix, [x.message for x in nav.exception])
            assert nav.sidebar.radio[0].value == target, (prefix, nav.sidebar.radio[0].value)
        print('PASS Inicio navigation buttons')
        # Every preloaded comparison must fill the company picker (a precedence bug once crashed this).
        comp = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
        comp.query_params['lang'] = 'es'
        comp.run()
        comp.sidebar.radio[0].set_value('Compare').run()
        quick = next(s for s in comp.selectbox if s.label == 'Comparaciones frecuentes')
        for option in quick.options[1:]:
            quick.set_value(option).run()
            assert not comp.exception, (option, [x.message for x in comp.exception])
            picked = next(m for m in comp.multiselect if m.label.startswith('Empresas')).value
            assert len(picked) >= 2, (option, picked)
            quick = next(s for s in comp.selectbox if s.label == 'Comparaciones frecuentes')
        print('PASS Comparar preloaded comparisons')


def capture_screenshots():
    """Run browser review outside restricted environments with local sockets."""
    import subprocess
    import time
    import socket
    from urllib.parse import urlencode
    from urllib.request import urlopen
    from playwright.sync_api import sync_playwright

    with real_connect(store.DB) as db:
        person = db.execute("SELECT name FROM entities WHERE kind='person' ORDER BY CASE WHEN name='Sami Haddadin' THEN 0 ELSE 1 END, name LIMIT 1").fetchone()
    if not person:
        raise RuntimeError('Import a person batch before capturing the profile screenshot.')
    output = ROOT / 'docs/screenshots'
    output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    base_url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen([str(ROOT / '.venv/bin/streamlit'), 'run', str(ROOT / 'app.py'),
                               '--server.port', str(port), '--server.headless', 'true'],
                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if server.poll() is not None:
                raise RuntimeError('Streamlit could not start.')
            try:
                with urlopen(base_url + '/_stcore/health', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.5)
        else:
            raise RuntimeError('Streamlit did not become ready.')
        cases = [
            ('inicio', {'atlas_page': 'Home'}),
            ('radar', {'atlas_page': 'Radar'}),
            ('evaluar_idea', {'atlas_page': 'Evaluate idea'}),
            ('people', {'atlas_page': 'People'}),
            ('perfil', {'atlas_page': 'People', 'atlas_person': person['name']}),
            ('empresa_boston_dynamics', {'atlas_page': 'Company', 'atlas_company': 'Boston Dynamics'}),
            ('mapa', {'atlas_page': 'Map', 'atlas_panel': '1'}),
        ]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chrome', headless=True)
            try:
                for width in (1500, 390):
                    for label, params in cases:
                        context = browser.new_context(viewport={'width': width, 'height': 900}, device_scale_factor=1)
                        page = context.new_page()
                        page.goto(base_url + '/?' + urlencode(params), wait_until='domcontentloaded')
                        page.wait_for_timeout(6000)
                        if page.locator('[data-testid="stException"]').count():
                            raise RuntimeError(f'Page error: {label} at {width}px')
                        path = output / f'{label}_{width}.png'
                        page.screenshot(path=str(path), full_page=True)
                        print('SCREENSHOT', path)
                        context.close()
            finally:
                browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


if '--screenshots' in sys.argv:
    capture_screenshots()
