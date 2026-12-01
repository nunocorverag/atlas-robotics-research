"""Atlas: Streamlit interface in Spanish.

Every page reads the same SQLite base. A fact appears only when its source checked out
(see atlas.store.VISIBLE); what failed verification stays visible in Revisión, never in the map.
"""
import json
import ast
import re
import threading
from contextvars import copy_context
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

from atlas.reproduce import bootstrap
from atlas.ui.cloud import configure, backend_select, ready
from atlas.export import LABELS, export_map
from atlas.pipeline import ask, report, research, synthesize, refresh_job_summary
from atlas.analysis import analyze, fill_verdict_classes, CLASSES
from atlas.context import cited_fact_ids, job_chain, segment_for_job
from atlas.interface import apply_style, heading, eyebrow, masthead, coverage, date_label, job_stamp, JOB_STATUS, field_label, unit_label
from atlas.store import GOOD_VERIFICATION, ROOT, VISIBLE, connect, import_inbox, import_legacy, rows
from atlas.ui.requests import show_requests
from atlas.requests import research_leads
from atlas.radar import research_entries
from atlas.evaluate import evaluate
from atlas.ui.radar import show_radar
from atlas.ui.evaluate import show_evaluate
from atlas.ui.views import show_home, show_people, visible_relations, display_relation, fact_value
from atlas.verify import verify
from mockup.charts import build_cash_figure
from mockup.economics import DEFAULTS, cumulative_series, first_year_cash, payback_month

st.set_page_config(page_title='Atlas de robótica', layout='wide')
apply_style()

STATUS = {
    'verified': 'cita verificada', 'number_on_page': 'cifra en la página', 'derived': 'derivada',
    'internal_source': 'entregable', 'number_not_in_quote': 'la cita no trae la cifra',
    'quote_not_found': 'no aparece en la fuente', 'fetch_failed': 'fuente inaccesible', 'unverified': 'sin verificar',
}
LAYER_BLOCKS = [
    ('Registro auditado o folleto', ['registro']), ('Lo que dice la empresa', ['empresa']),
    ('Lo que reportan prensa y analistas', ['prensa', 'analista']), ('Lo que ve quien lo opera', ['operador']),
    ('De los entregables semanales', ['entregable']),
]
PAGES = ['Inicio', 'Encargos', 'Radar', 'Panorama', 'Informe', 'Evaluar idea', 'Personas', 'Mapa', 'Empresa', 'Comparar', 'Rejilla', 'Preguntar', 'Trabajos', 'Revisión',
         'Métodos', 'Simulador', 'Rentabilidad']

if 'view' not in st.session_state and st.query_params.get('atlas_page') in PAGES:
    st.session_state['view'] = st.query_params['atlas_page']
if 'selected_request' not in st.session_state and st.query_params.get('atlas_request', '').isdigit():
    st.session_state['selected_request'] = int(st.query_params['atlas_request'])
if 'person' not in st.session_state and st.query_params.get('atlas_person'):
    st.session_state['person'] = st.query_params['atlas_person']
if 'company' not in st.session_state and st.query_params.get('atlas_company'):
    st.session_state['company'] = st.query_params['atlas_company']
if 'panorama_segment' not in st.session_state and st.query_params.get('atlas_segment'):
    st.session_state['panorama_segment'] = st.query_params['atlas_segment']
if 'map_panel' not in st.session_state and st.query_params.get('atlas_panel') == '1':
    st.session_state['map_panel'] = True


def database_mtime(db):
    path = Path(db.execute('PRAGMA database_list').fetchone()['file'])
    return tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in (path, Path(str(path) + '-wal')))


@st.cache_data(show_spinner=False)
def archive_counts(_db, mtime):
    entities = rows(_db, "SELECT * FROM entities WHERE kind='company' AND segment IS NOT NULL AND segment!='' ORDER BY name")
    values = [row['value'] for row in rows(_db, f'SELECT value FROM facts WHERE {VISIBLE}')]
    numeric = 0
    for value in values:
        try:
            float(value)
            numeric += 1
        except (TypeError, ValueError):
            pass
    return {
        'entities': entities,
        'total': _db.execute('SELECT COUNT(*) FROM facts').fetchone()[0],
        'visible': _db.execute(f'SELECT COUNT(*) FROM facts WHERE {VISIBLE}').fetchone()[0],
        'numeric': numeric,
        'literal': _db.execute("SELECT COUNT(*) FROM facts WHERE verification='verified'").fetchone()[0],
        'flagged': _db.execute(f"SELECT COUNT(*) FROM facts WHERE NOT ({VISIBLE}) AND review!='rejected'").fetchone()[0],
        'running': _db.execute("SELECT COUNT(*) FROM jobs WHERE status='running'").fetchone()[0],
    }

bootstrap()
runtime = configure()

with connect() as db:
    if db.execute('SELECT COUNT(*) FROM entities').fetchone()[0] == 0:
        import_legacy(db)
        import_inbox(db)

st.sidebar.markdown('<div class="atlas-brand"><div class="wordmark">Atlas<span>.</span></div>'
                    '<p>Observatorio de robótica</p></div>', unsafe_allow_html=True)
if '_open_view' in st.session_state:  # navigation requested by a button, applied before the radio exists
    st.session_state['view'] = st.session_state.pop('_open_view')
if '_open_job' in st.session_state:
    st.session_state['selected_job'] = st.session_state.pop('_open_job')
    st.session_state['view'] = 'Trabajos'
if '_open_company' in st.session_state:
    st.session_state['company'] = st.session_state.pop('_open_company')
    st.session_state['view'] = 'Empresa'
if '_open_person' in st.session_state:
    st.session_state['person'] = st.session_state.pop('_open_person')
    st.session_state['view'] = 'Personas'
page = st.sidebar.radio('Explorar y trabajar', PAGES, key='view', label_visibility='collapsed')
# Keep the current place in the address so a reload lands on the same page, company, person or segment.
_qp = st.query_params
if _qp.get('atlas_page') != page:
    _qp['atlas_page'] = page
for _key, _param, _page in (('company', 'atlas_company', 'Empresa'), ('person', 'atlas_person', 'Personas'),
                            ('panorama_segment', 'atlas_segment', 'Panorama'), ('selected_request', 'atlas_request', 'Encargos')):
    _value = st.session_state.get(_key)
    if page == _page and _value:
        if _qp.get(_param) != str(_value):
            _qp[_param] = str(_value)
    elif _param in _qp:
        del _qp[_param]
if page != 'Mapa' and 'atlas_panel' in _qp:
    del _qp['atlas_panel']
st.sidebar.markdown('<div class="sidebar-foot"><strong>Quién paga y quién espera</strong>'
                    'Un archivo de empresas, fuentes<br>y preguntas abiertas.</div>', unsafe_allow_html=True)


def seg_label(s):
    return LABELS.get(s, s or 'sin segmento')


def fact_label(f):
    return f"{field_label(f['field'])}: {fact_value(f)}"


def show_fact(f):
    with st.expander(f"[f{f['id']}] {fact_label(f)} · {STATUS.get(f['verification'], f['verification'])}"):
        claim = f['claim'] or ''
        if claim.startswith(f['field'] + ':'):
            claim = field_label(f['field']) + claim[len(f['field']):]
        st.write(claim)
        if f['quote']:
            st.caption(f"“{f['quote']}”")
        if f.get('derivation'):
            st.caption('Derivada: ' + f['derivation'])
        meta = ' · '.join(x for x in (f['publisher'], f['published'], f['as_of'] and f'dato a {f["as_of"]}') if x)
        if meta:
            st.caption(meta)
        if str(f['url']).startswith('http'):
            st.link_button('Abrir fuente', f['url'])
        elif f['url']:
            st.caption('Fuente: ' + f['url'])
        if f.get('fetch_failed_at'):
            st.warning('Fuente caída desde ' + date_label(f['fetch_failed_at']))


def open_job(job_id):
    st.session_state['_open_job'] = job_id
    st.rerun()


def launch_research(prompt, backend, parent_job_id=None):
    if not ready(backend, web=True):
        return
    def run_job():
        with connect() as job_db:
            try:
                research(job_db, prompt, backend, parent_job_id=parent_job_id)
            except Exception:
                pass  # The persistent job records the error.
    context = copy_context()
    threading.Thread(target=lambda: context.run(run_job), daemon=True).start()
    st.success('Investigación lanzada. El avance y el resultado quedan en Trabajos.')


def launch_selected_research(action, *args, message='Investigación lanzada. Consulta el avance en Trabajos y actualiza la página.', **kwargs):
    def run_job():
        with connect() as job_db:
            try:
                action(job_db, *args, **kwargs)
            except Exception:
                pass  # The persistent research job records the error.
    context = copy_context()
    threading.Thread(target=lambda: context.run(run_job), daemon=True).start()
    st.success(message)


def launch_request_research(request_id, lead_ids, backend):
    if not ready(backend, web=True):
        return
    launch_selected_research(research_leads, request_id, backend, lead_ids=lead_ids)


def launch_radar_research(entry_ids, backend):
    if not ready(backend, web=True):
        return
    launch_selected_research(research_entries, entry_ids, backend)


def launch_evaluation(idea, backend):
    if not ready(backend):
        return
    launch_selected_research(evaluate, idea, backend, message='Evaluación en curso. Actualiza Evaluar idea para ver el avance y el documento.')


def launch_analysis(prompt, backend, segment=None, companies=None):
    if not ready(backend):
        return
    def run_job():
        with connect() as job_db:
            try:
                analyze(job_db, prompt, backend, segment, companies)
            except Exception:
                pass
    context = copy_context()
    threading.Thread(target=lambda: context.run(run_job), daemon=True).start()
    st.success('Análisis en curso. El avance y el documento quedan en Informe y Trabajos.')


ANALYSIS_STEPS = [('scope:', 'Definiendo qué empresas entran'), ('evidence:', 'Reuniendo la evidencia verificada'),
                  ('quality retry', 'Reescribiendo un borrador flojo'), ('writing complete', 'Revisando cada cifra contra su fuente'),
                  ('export complete', 'Listo')]


def analysis_progress(log_text):
    """Plain Spanish step and a progress fraction from the job log."""
    done = [i for i, (marker, _) in enumerate(ANALYSIS_STEPS) if marker in (log_text or '')]
    step = max(done) if done else -1
    label = ANALYSIS_STEPS[step][1] if step >= 0 else 'Arrancando'
    facts = re.search(r'evidence: (\d+) facts', log_text or '')
    if facts and step <= 1:
        label += f' ({facts.group(1)} cifras)'
    return label, (step + 1) / len(ANALYSIS_STEPS)


def show_analysis(db, job):
    result = json.loads(job['result_json'] or '{}')
    if job['status'] == 'running':
        label, fraction = analysis_progress(job['log'])
        st.progress(min(fraction, 0.95), text=label)
        st.caption('El documento aparece aquí al terminar. Usa Actualizar estado para ver el avance.')
        return
    if job['status'] == 'failed':
        st.error((job['log'] or '').strip().split('\n')[-1])
        return
    path = Path(result.get('markdown', ''))
    if not path.is_file():
        st.warning('No se encontró el documento guardado.')
        return
    if result.get('guards'):
        st.warning('Revisión editorial pendiente: hay pasajes marcados en el documento.')
        with st.expander('Pasajes marcados para revisión'):
            raw = json.loads(Path(result['json']).read_text())['output']
            for location, errors in result['guards'].items():
                st.markdown('**' + location + '**')
                st.code(json.dumps(errors, ensure_ascii=False))
                try:
                    section, index = ast.literal_eval(location)
                    if section in ('title', 'deck'): passage = raw[section]
                    elif section in ('opening', 'missing', 'questions'): passage = raw[section][index]
                    else:
                        kind, number = section.split('.')
                        if kind == 'heading':
                            st.write(raw['parts'][int(number)]['heading'])
                            continue
                        node = raw[kind][int(number)]
                        passage = node['paragraphs'][index] if kind == 'parts' else node[index]
                    st.write(passage)
                except (ValueError, KeyError, TypeError, SyntaxError, NameError):
                    pass
    st.markdown(path.read_text())
    for fid in sorted(cited_fact_ids(Path(result['cited_markdown']).read_text())):  # also [f12, f13]
        fact = db.execute(f'SELECT * FROM facts WHERE id=? AND {VISIBLE}', (int(fid),)).fetchone()
        if fact:
            show_fact(dict(fact))
    cols = st.columns(3)
    for col, label, key in zip(cols, ('Descargar Markdown', 'Descargar Word', 'Descargar con citas'), ('markdown', 'docx', 'cited_markdown')):
        file = result.get(key)
        if file and Path(file).is_file():
            col.download_button(label, Path(file).read_bytes(), file_name=Path(file).name, key=job['id'] + key)


def show_result(db, result):
    text = result.get('answer') or result.get('summary')
    if not text:
        st.info('Todavía no hay un resultado para leer.')
        return
    if result.get('unsupported_numbers') or result.get('unsupported_citations') or result.get('missing_citations'):
        st.warning('Borrador por revisar: hay cifras o citas que no pasaron el control automático.')
    elif result.get('summary_source') == 'model':
        st.caption('Síntesis automática. El control de citas y cifras no confirma la interpretación de cada afirmación.')
    if result.get('preserved_previous'):
        st.info('Se conserva la lectura anterior. Este intento queda en el historial de versiones.')
    if result.get('failed_entities'):
        st.warning('Investigación parcial. No se completaron: ' + ', '.join(result['failed_entities']))
    ids = sorted(cited_fact_ids(text))
    visible_ids = {f['id'] for f in rows(db, f'SELECT id FROM facts WHERE {VISIBLE}')}
    stale = sorted(set(ids) - visible_ids)
    if stale:
        st.warning('Esta lectura cita evidencia que ahora requiere revisión: ' + ', '.join(f'[f{i}]' for i in stale) + '. Consulta sus fuentes antes de usar la conclusión.')
    st.markdown(text)
    if ids:
        with st.expander(f'Consultar evidencia citada ({len(ids)})'):
            for fid in ids:
                f = db.execute('SELECT * FROM facts WHERE id=?', (fid,)).fetchone()
                if f:
                    show_fact(dict(f))


def continue_job(db, job):
    st.subheader('Continuar desde este trabajo')
    st.caption('La consulta conserva el contexto y la evidencia de esta conversación. '
               'Ampliar busca fuentes nuevas y guarda un trabajo enlazado al anterior.')
    with st.form('continue_' + job['id']):
        question = st.text_area('Siguiente pregunta o ampliación',
                                placeholder='¿Cuál tiene evidencia de clientes industriales? ¿Qué falta para comparar costos?')
        backend = backend_select('Investigador para ampliar', ['codex', 'claude', 'agy'], web=True)
        a, b = st.columns(2)
        local = a.form_submit_button('Preguntar sobre este trabajo', disabled=not ready(show_message=False), type='primary')
        web = b.form_submit_button('Ampliar investigación en la web', disabled=not ready(backend, web=True, show_message=False))
    if (local or web) and not question.strip():
        st.info('Escribe qué quieres preguntar o ampliar.')
    elif local and ready():
        try:
            with st.spinner('Consultando la evidencia de este trabajo'):
                result = ask(db, question, parent_job_id=job['id'])
            open_job(result['job'])
        except Exception as exc:
            st.error(f'No se pudo responder: {exc}')
    elif web:
        launch_research(question, backend, job['id'])


with connect() as db:
    counts = archive_counts(db, database_mtime(db))
    entities = counts['entities']
    segments = sorted({e['segment'] for e in entities}, key=lambda s: (s != 'vision computacional', seg_label(s)))
    total, visible, literal, flagged, running = (counts[k] for k in ('total', 'visible', 'literal', 'flagged', 'running'))
    masthead(page, len(entities), len(segments))
    with st.sidebar.expander('Estado del archivo'):
        st.caption(f'{visible} registros visibles de {total}\n\n{literal} con cita literal\n\n'
                   f'{flagged} por revisar\n\n{running} trabajos en curso')

    if page == 'Inicio':
        show_home(db, entities, segments, counts['numeric'], show_result, show_fact, ask, open_job)

    elif page == 'Encargos':
        show_requests(db, launch_request_research)

    elif page == 'Radar':
        show_radar(db, launch_radar_research)

    elif page == 'Evaluar idea':
        show_evaluate(db, launch_evaluation, show_fact, analysis_progress)

    elif page == 'Informe':
        heading('Informe', 'Un análisis de la evidencia verificada, con la rejilla aplicada.', 'Mesa de escritura')
        request = st.text_area('Pedido de análisis', placeholder='Dame un análisis sobre cuadrúpedos')
        a, b = st.columns(2)
        segment = a.selectbox('Segmento opcional', ['Automático'] + segments, format_func=lambda s: s if s == 'Automático' else seg_label(s))
        backend = backend_select('Redactor', ['claude', 'codex', 'ollama'], container=b)
        if st.button('Escribir análisis', disabled=not ready(show_message=False), type='primary') and request.strip():
            launch_analysis(request.strip(), backend, None if segment == 'Automático' else segment)
        history = rows(db, "SELECT * FROM jobs WHERE kind='analysis' ORDER BY started DESC LIMIT 30")
        if history:
            st.markdown('#### Análisis anteriores')
            chosen = st.selectbox('Seleccionar informe', [j['id'] for j in history],
                                  format_func=lambda x: next(j['prompt'] + ' · ' + JOB_STATUS.get(j['status'], j['status']) for j in history if j['id'] == x))
            if st.button('Actualizar estado'):
                st.rerun()
            show_analysis(db, next(j for j in history if j['id'] == chosen))

    elif page == 'Personas':
        show_people(db, show_fact)

    elif page == 'Preguntar':
        heading('Abrir una investigación.', 'Consulta lo que sabemos o empieza una investigación con fuentes nuevas.',
                'Mesa de investigación')
        prompt = st.text_area('Pregunta o pedido', key='question',
                              placeholder='Escribe tu pregunta o el tema que quieres investigar')
        with st.expander('Opciones de investigación'):
            backend = backend_select('Investigador web', ['codex', 'claude', 'agy'], web=True)
            st.caption('Las consultas a la base usan el modelo disponible. El investigador web busca evidencia nueva y guarda el resultado en Trabajos.')
        b1, b2, b3 = st.columns(3)
        if b1.button('Responder con la base', disabled=not ready(show_message=False), type='primary') and prompt.strip() and ready():
            with st.spinner('Consultando la base'):
                try:
                    result = ask(db, prompt)
                    st.session_state.setdefault('history', []).insert(0, (prompt, result['answer'], result['unsupported_numbers']))
                except Exception as exc:
                    st.error(f'No se pudo responder: {exc}')
        if b2.button('Investigar en la web', disabled=not ready(backend, web=True, show_message=False)) and prompt.strip():
            launch_research(prompt, backend)
        if b3.button('Actualizar'):
            st.rerun()
        st.caption('Con la base: consulta la evidencia guardada. En la web: amplía el archivo con fuentes nuevas.')
        recent = rows(db, "SELECT * FROM jobs WHERE kind='research' AND status='done' ORDER BY started DESC LIMIT 3")
        if recent and not st.session_state.get('history'):
            st.divider()
            eyebrow('Retomar una investigación')
            for job in recent:
                if st.button(job['prompt'], key='recent_' + job['id'], type='tertiary'):
                    open_job(job['id'])
                st.caption(date_label(job['started']))
        for question, answer_text, bad in st.session_state.get('history', []):
            st.markdown(f'**{question}**')
            st.write(answer_text)
            if bad:
                st.warning('Cifras sin respaldo en los hechos citados: ' + ', '.join(bad))
            for fid in sorted(set(re.findall(r'\[f(\d+)\]', answer_text)), key=int):
                f = db.execute('SELECT * FROM facts WHERE id=?', (fid,)).fetchone()
                if f:
                    show_fact(dict(f))
            st.divider()
        jobs = rows(db, "SELECT id,prompt,backend,started,log FROM jobs WHERE status='running' AND kind='research' ORDER BY started DESC")
        for j in jobs:
            st.info(f"En curso ({j['backend']}): {j['prompt']}")
            st.code((j['log'] or '').strip()[-1500:] or 'arrancando')

    elif page == 'Mapa':
        heading('Las relaciones del sector.', 'Explora empresas, personas, eventos y compradores. Selecciona un nodo para abrir su evidencia.', 'Mapa de robótica')
        if st.button('Enfocar panel IROS', key='map_iros'):
            st.session_state['map_panel'] = True
        with TemporaryDirectory() as tmp:
            map_path = Path(tmp) / 'atlas_mapa.html'
            export_map(db, map_path)
            html = map_path.read_text()
        if st.session_state.get('map_panel'):
            html = html.replace("if (params.get('panel') === 'iros') focusPanel();", "focusPanel();")
        components.html(html, height=740, scrolling=False)
        st.download_button('Descargar mapa sin conexión', html, file_name='atlas_mapa.html', mime='text/html')

    elif page == 'Panorama':
        selector, _ = st.columns([1, 2])
        with selector:
            segment = st.selectbox('Segmento', segments, format_func=seg_label, key='panorama_segment')
        heading(seg_label(segment), 'Quién compra, qué se vende y qué falta demostrar.', 'Panorama del sector')
        members = [e for e in entities if e['segment'] == segment]
        segment_rows = rows(db, 'SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id '
                               'WHERE COALESCE(e.segment,f.segment)=?', (segment,))
        segment_good = [f for f in segment_rows if f['verification'] in GOOD_VERIFICATION and f['review'] != 'rejected']
        gaps = rows(db, 'SELECT DISTINCT text FROM gaps WHERE segment=?', (segment,))
        reading, rail = st.columns([2.4, 1], gap='large')
        with rail, st.container(key='panorama_rail'):
            eyebrow('En este segmento')
            coverage([('empresas', len(members)), ('evidencias visibles', len(segment_good))])
            literal_count = sum(f['verification'] == 'verified' for f in segment_good)
            st.caption(f'{literal_count} con cita literal. Las cifras conservan la fecha y el contexto de su fuente.')
            st.divider()
            st.subheader('Seguir investigando')
            related_jobs = [j for j in rows(db, "SELECT * FROM jobs WHERE kind='research' AND status='done' ORDER BY started DESC")
                            if segment_for_job(db, j['id']) == segment]
            if related_jobs:
                choices = {j['id']: j for j in related_jobs}
                labels = {j['id']: f"{i + 1:02d} · {j['prompt']}" for i, j in enumerate(related_jobs)}
                chosen = st.selectbox('Investigaciones para leer o ampliar', list(choices),
                                       format_func=labels.get)
                st.caption(date_label(choices[chosen]['started']))
                if st.button('Abrir trabajo y continuar', type='primary'):
                    open_job(chosen)
            else:
                st.caption('Todavía no hay una investigación completa de este segmento.')
            st.divider()
            with st.expander('Actualizar esta lectura'):
                st.caption('Genera una nueva síntesis a partir de la evidencia guardada en este segmento.')
                if st.button('Generar o actualizar síntesis con la base', disabled=not ready(show_message=False), key='summarize_segment') and ready():
                    try:
                        with st.spinner('Resumiendo la evidencia del segmento'):
                            result = synthesize(db, segment)
                        if result['unsupported_numbers'] or result['unsupported_citations'] or result.get('missing_citations'):
                            st.warning('La nueva síntesis necesita revisión. Se conserva la última versión publicada.')
                            show_result(db, result)
                    except Exception as exc:
                        st.error(f'No se pudo actualizar la síntesis: {exc}')
            st.download_button('Descargar reporte', report(db, segment), file_name=f'atlas_{segment}.md', width='stretch')
        with reading, st.container(key='reading'):
            overview, companies_tab, sources_tab, gaps_tab = st.tabs(['Lectura', 'Empresas', 'Evidencia', 'Preguntas abiertas'])
            with overview:
                summary = db.execute("SELECT summary FROM segment_summaries WHERE segment=? AND origin='sintesis'", (segment,)).fetchone()
                if summary:
                    show_result(db, {'summary': summary['summary']})
                else:
                    st.subheader('Una lectura todavía por construir.')
                    st.write('Ya puedes explorar las empresas y sus fuentes. Cuando haya evidencia suficiente, '
                             'usa «Actualizar esta lectura» para preparar la síntesis del segmento.')
                drafts = rows(db, "SELECT summary,origin FROM segment_summaries WHERE segment=? AND origin!='sintesis'", (segment,))
                if drafts:
                    with st.expander('Notas originales del investigador'):
                        st.caption('Borradores anteriores a la síntesis; pueden contener afirmaciones pendientes de revisión.')
                        for draft in drafts:
                            st.markdown(draft['summary'])
                            st.divider()
            with companies_tab:
                for e in members:
                    name_col, count_col = st.columns([4, 1])
                    with name_col:
                        if st.button(e['name'], key='company_' + str(e['id']), type='tertiary'):
                            st.session_state['_open_company'] = e['name']
                            st.rerun()
                    fs = [f for f in segment_good if f['entity_id'] == e['id']]
                    count_col.caption(f'{len(fs)} evidencias')
                    st.caption(' · '.join(x for x in (e['country'], e['status']) if x))
                    st.write(e['who_pays'] or 'Comprador aún sin documentar.')
                    st.divider()
            with sources_tab:
                st.caption('Cada registro mantiene su fuente, cita y estado de verificación.')
                for f in segment_good:
                    show_fact(f)
                if not segment_good:
                    st.info('Todavía no hay evidencia que haya pasado la verificación.')
                voices = rows(db, 'SELECT v.*,e.name FROM voices v LEFT JOIN entities e ON e.id=v.entity_id '
                                  f'WHERE (e.segment=? OR v.segment=?) AND v.{VISIBLE.replace(" review", " v.review")}', (segment, segment))
                if voices:
                    st.subheader('Voces de fuera')
                    for v in voices:
                        st.markdown(f"**{v['name'] or v['publisher'] or ''}** · {v['layer']}\n\n{v['claim']} [Fuente]({v['url']})")
            with gaps_tab:
                if gaps:
                    for i, g in enumerate(gaps, 1):
                        st.markdown(f"**{i:02d}** · {g['text']}")
                        st.divider()
                else:
                    st.caption('Aún no se han registrado preguntas abiertas. Esto no significa que la investigación esté completa.')

    elif page == 'Rejilla':
        heading('La misma pregunta, empresa por empresa.', 'Plazo, venta repetida, sustituto y margen.', 'Rejilla de análisis')
        segment = st.selectbox('Segmento', ['Todos'] + segments, format_func=lambda s: s if s == 'Todos' else seg_label(s))
        verdict_filter = st.selectbox('Clase de veredicto', ['Todas'] + list(CLASSES))
        q = ("SELECT e.id,e.name AS Empresa,e.segment AS Segmento,g.q1_plazo AS Plazo,g.q2_venta_repetida AS 'Venta repetida',"
             "g.q3_sustituto AS Sustituto,g.q4_margen AS Margen,g.verdict AS Veredicto,g.verdict_class AS Clase FROM entities e LEFT JOIN grid g ON g.entity_id=e.id "
             "AND g.review!='rejected' WHERE e.segment IS NOT NULL AND e.segment!=''")
        args = []
        if segment != 'Todos':
            q += ' AND e.segment=?'
            args.append(segment)
        if verdict_filter != 'Todas':
            q += ' AND COALESCE(g.verdict_class,\'sin base\')=?'
            args.append(verdict_filter)
        grid_rows = rows(db, q + ' ORDER BY e.segment,e.name', args)
        for r in grid_rows:
            r['Clase'] = r['Clase'] if r['Clase'] in CLASSES else 'sin base'
        df = pd.DataFrame(grid_rows).fillna('sin dato')
        if 'Segmento' in df:
            df['Segmento'] = df['Segmento'].map(seg_label)
        for r in grid_rows:
            r['Clase'] = r['Clase'] if r['Clase'] in CLASSES else 'sin base'
        if grid_rows:
            # One stacked bar per segment: how many companies pass, partially pass, fail or lack evidence.
            counts = pd.DataFrame([{'Segmento': seg_label(r['Segmento']), 'Clase': r['Clase']} for r in grid_rows])
            counts = counts.groupby(['Segmento', 'Clase']).size().reset_index(name='Empresas')
            order = counts.groupby('Segmento')['Empresas'].sum().sort_values().index.tolist()
            fig = px.bar(counts, y='Segmento', x='Empresas', color='Clase', orientation='h',
                         category_orders={'Clase': list(CLASSES), 'Segmento': order},
                         color_discrete_map={'pasa': '#3f7d5a', 'parcial': '#d9a441', 'no pasa': '#b5523b', 'sin base': '#c9c9bf'})
            fig.update_layout(paper_bgcolor='#f6f4ee', plot_bgcolor='#f6f4ee', height=max(220, 34 * len(order) + 90),
                              margin=dict(l=10, r=10, t=10, b=10), legend_title_text='', legend_orientation='h',
                              legend_y=-0.15, xaxis_title='Empresas', yaxis_title='', bargap=0.35)
            st.plotly_chart(fig, width='stretch')
            total = len(grid_rows)
            passed = sum(r['Clase'] == 'pasa' for r in grid_rows)
            empresa = 'empresa' if total == 1 else 'empresas'
            st.caption(f'{passed} de {total} {empresa} pasan la rejilla. "Sin base" es un blanco honesto: falta evidencia para juzgar.')
        if not df.empty:
            class_colors = {'pasa': '#d6eedf', 'parcial': '#f9edc9', 'no pasa': '#f7d8d1', 'sin base': '#e7e8e2'}
            styled = df.drop(columns=['id']).style.map(lambda value: 'background-color: ' + class_colors.get(value, '#e7e8e2'), subset=['Clase'])
            st.dataframe(styled, hide_index=True, width='stretch', height=600,
                         column_config={c: st.column_config.TextColumn(c, width='small', help='Abre la ficha para leer la respuesta completa') for c in ('Plazo', 'Venta repetida', 'Sustituto', 'Margen')})
        if grid_rows:
            selected_grid = st.selectbox('Abrir respuestas de', [r['Empresa'] for r in grid_rows])
            item = next(r for r in grid_rows if r['Empresa'] == selected_grid)
            st.markdown(f"**{item['Clase'] or 'sin base'}** · {item['Veredicto'] or 'sin dato'}")
            for field in ('Plazo', 'Venta repetida', 'Sustituto', 'Margen'):
                st.write('**' + field + '.** ' + (item[field] or 'sin dato'))
        st.caption('"sin dato" es un blanco honesto: se buscó y no hay fuente.')

    elif page == 'Empresa':
        eyebrow('Directorio de empresas')
        profiles = entities
        selected_name = st.session_state.get('company')
        if selected_name and not any(e['name'] == selected_name for e in profiles):
            profiles = entities + rows(db, 'SELECT * FROM entities WHERE name=?', (selected_name,))
        names = [e['name'] for e in profiles]
        default = names.index('Unitree') if 'Unitree' in names else 0
        selected = st.selectbox('Empresa', names, index=default if 'company' not in st.session_state else None, key='company')
        e = next(x for x in profiles if x['name'] == selected)
        heading(selected)
        st.caption(' · '.join(x for x in (seg_label(e['segment']), e['outcome'], e['country'], e['status']) if x))
        facts = rows(db, 'SELECT * FROM facts WHERE entity_id=? ORDER BY id', (e['id'],))
        voices = rows(db, 'SELECT * FROM voices WHERE entity_id=? ORDER BY id', (e['id'],))
        good = [f for f in facts if f['verification'] in GOOD_VERIFICATION and f['review'] != 'rejected']
        kpi_prefixes = [
            ('Capital', ('capital_raised',)), ('Valuación', ('last_valuation',)),
            ('Ingresos', ('revenue_',)), ('Utilidad o pérdida', ('net_income_', 'net_loss_')),
            ('Precio por unidad', ('unit_price_usd', 'unit_price_cny', 'unit_price_eur')),
        ]
        kpis = []
        for label, prefixes in kpi_prefixes:
            matches = [f for f in good if f['field'].startswith(prefixes)]
            if matches:
                f = max(matches, key=lambda item: (item['as_of'] or '', item['id']))
                if label == 'Utilidad o pérdida':  # say which one, with its year
                    loss = f['field'].startswith('net_loss_') or str(f['value']).startswith('-')
                    label = ('Pérdida' if loss else 'Utilidad') + (f" {f['as_of'][:4]}" if f['as_of'] else '')
                kpis.append((label, fact_value(f).lstrip('-'), f))
        if kpis:
            coverage([(label, value) for label, value, _ in kpis])
            with st.expander('Fuentes de los indicadores'):
                for _, _, f in kpis:
                    show_fact(f)
        else:
            st.caption('Todavía no hay indicadores financieros que hayan pasado la verificación.')
        st.write('**Quién paga.** ' + (e['who_pays'] or 'sin dato'))
        if e['business_model']:
            st.write('**Modelo.** ' + e['business_model'])
        g = db.execute('SELECT * FROM grid WHERE entity_id=?', (e['id'],)).fetchone()
        if g:
            st.markdown(f"**Plazo que exige la unidad.** {g['q1_plazo'] or 'sin dato'}  \n"
                        f"**La venta se repite.** {g['q2_venta_repetida'] or 'sin dato'}  \n"
                        f"**Sustituto.** {g['q3_sustituto'] or 'sin dato'}  \n"
                        f"**Margen.** {g['q4_margen'] or 'sin dato'}  \n"
                        f"**Veredicto.** {g['verdict'] or 'sin dato'}")
        series = {}
        for f in good:
            year = re.search(r'(20\d{2})$', f['field'])
            year = year.group(1) if year else (f['as_of'] or '')[:4]
            try:
                number = float(f['value'])
            except (TypeError, ValueError):
                continue
            if not re.fullmatch(r'20\d{2}', year):
                continue
            measure = re.sub(r'_20\d{2}$', '', f['field'])
            series.setdefault((measure, f['unit']), {})[year] = (number, f)
        timelines = [(key, sorted(points.items())) for key, points in series.items() if len(points) >= 2]
        if timelines:
            st.markdown('#### Evolución de cifras verificadas')
            for (measure, unit), points in timelines:
                frame = pd.DataFrame({'Año': [year for year, _ in points], 'Valor': [data[0] for _, data in points]})
                fig = px.line(frame, x='Año', y='Valor', markers=True)
                fig.update_layout(title=f'{field_label(measure)} · {unit_label(unit)}',
                                  paper_bgcolor='#f6f4ee', plot_bgcolor='#f6f4ee', height=290,
                                  margin=dict(l=15, r=15, t=48, b=15))
                st.plotly_chart(fig, width='stretch')
                with st.expander('Fuentes de la serie'):
                    for _, (_, f) in points:
                        show_fact(f)
        people = list({r['other_id']: r for r in visible_relations(db, e['id']) if r['kind'] == 'person'}.values())
        if people:
            st.markdown('#### Personas vinculadas')
            for person in people:
                if st.button(f"{person['name']} · {display_relation(person['type'])}", key='company_person_' + str(person['other_id']), type='tertiary'):
                    st.session_state['_open_person'] = person['name']
                    st.rerun()
        for title, layers in LAYER_BLOCKS:
            fs = [f for f in good if f['layer'] in layers]
            vs = [v for v in voices if v['layer'] in layers and v['verification'] in GOOD_VERIFICATION and v['review'] != 'rejected']
            if not fs and not vs:
                continue
            st.markdown(f'#### {title}')
            for f in fs:
                show_fact(f)
            for v in vs:
                st.markdown(f"> {v['claim']}  \n> *{v['publisher'] or ''}* · [fuente]({v['url']})")
        bad = [f for f in facts if f not in good]
        if bad:
            with st.expander(f'Cifras que no pasaron la verificación ({len(bad)})'):
                for f in bad:
                    show_fact(f)
        products = rows(db, f'''SELECT name AS Producto, CASE WHEN price_fact_id IN (SELECT id FROM facts WHERE {VISIBLE}) THEN price_usd END AS "Precio USD",notes AS Notas FROM products WHERE entity_id=?''', (e['id'],))
        if products:
            st.markdown('#### Productos')
            st.dataframe(pd.DataFrame(products).astype(object).where(pd.DataFrame(products).notna(), 'sin dato').astype(str), hide_index=True)
        rel = rows(db, f'SELECT r.type AS Relación,t.name AS Con FROM relations r JOIN entities t ON t.id=r.target_entity WHERE r.source_entity=? AND (r.fact_id IS NULL OR r.fact_id IN (SELECT id FROM facts WHERE {VISIBLE}))', (e['id'],))
        if rel:
            st.markdown('#### Dueños, compras y socios')
            st.dataframe(pd.DataFrame([{'Relación': display_relation(r['Relación']), 'Con': r['Con']} for r in rel]), hide_index=True)
        gaps = rows(db, 'SELECT text FROM gaps WHERE entity_id=?', (e['id'],))
        for x in gaps:
            st.caption('No se encontró: ' + x['text'])

    elif page == 'Comparar':
        heading('Poner los datos en perspectiva.', 'Compara empresas a partir de cifras con fuente.', 'Comparar')
        picks = [('Universal Robots', 'Rethink Robotics'), ('Boston Dynamics', 'Unitree'),
                 ('ANYbotics', 'Deep Robotics')]
        labels = ['Elegir empresas'] + [' y '.join(p) for p in picks]
        quick = st.selectbox('Comparaciones frecuentes', labels)
        defaults = list(picks[labels.index(quick) - 1]) if quick != 'Elegir empresas' else []
        selected = st.multiselect('Empresas (2 a 4)', [e['name'] for e in entities], default=[n for n in defaults if n in {e['name'] for e in entities}], max_selections=4, placeholder='Elige 2 a 4 empresas')
        if len(selected) >= 2:
            selected_ids = [e['id'] for e in entities if e['name'] in selected]
            marks = ','.join('?' for _ in selected_ids)
            comparable = rows(db, f'''SELECT e.name,f.* FROM facts f JOIN entities e ON e.id=f.entity_id
                WHERE e.id IN ({marks}) AND f.{VISIBLE.replace(' review', ' f.review')} ORDER BY f.as_of DESC,f.id DESC''', selected_ids)
            measures = {}
            for fact in comparable:
                label = field_label(fact['field']) + ' · ' + unit_label(fact['unit'])
                measures.setdefault(label, {}).setdefault(fact['name'], f"{fact_value(fact)} [f{fact['id']}]")
            if measures:
                st.markdown('#### Cifras alineadas por medida')
                st.dataframe(pd.DataFrame([{'Medida': label, **{name: values.get(name, 'sin dato') for name in selected}}
                                           for label, values in measures.items()]), hide_index=True, width='stretch')
            cards = st.columns(len(selected))
            for col, name in zip(cards, selected):
                company = next(e for e in entities if e['name'] == name)
                with col, st.container(border=True):
                    st.subheader(name)
                    st.caption(seg_label(company['segment']) + ' · ' + (company['outcome'] or 'sin dato'))
                    grid = db.execute("SELECT * FROM grid WHERE entity_id=? AND review!='rejected'", (company['id'],)).fetchone()
                    if grid:
                        for label, key in (('Plazo', 'q1_plazo'), ('Venta repetida', 'q2_venta_repetida'), ('Sustituto', 'q3_sustituto'), ('Margen', 'q4_margen'), ('Veredicto', 'verdict')):
                            st.markdown('**' + label + '.** ' + (grid[key] or 'sin dato'))
                    methods = rows(db, 'SELECT m.name FROM entity_methods em JOIN methods m ON m.id=em.method_id WHERE em.entity_id=?', (company['id'],))
                    st.write('**Método.** ' + ', '.join(m['name'] for m in methods) if methods else '**Método.** sin dato')
                    people = [r['name'] for r in visible_relations(db, company['id']) if r['kind'] == 'person']
                    st.write('**Personas.** ' + (', '.join(people) if people else 'sin dato'))
                    for fact in rows(db, f'SELECT * FROM facts WHERE entity_id=? AND {VISIBLE} ORDER BY field,as_of', (company['id'],)):
                        show_fact(fact)
            if st.button('Escribir comparación', disabled=not ready(show_message=False)):
                launch_analysis('Comparar ' + ' y '.join(selected), 'gemini' if runtime['budget'] is not None else 'claude', companies=selected)
        st.divider()
        fields = [r['field'] for r in rows(db, f"SELECT field,COUNT(DISTINCT entity_id) n FROM facts WHERE entity_id IS NOT NULL AND {VISIBLE} GROUP BY field HAVING n>=3 ORDER BY n DESC")]
        if len(fields) > 1:
            a, b, c3 = st.columns(3)
            x = a.selectbox('Eje horizontal', fields, index=fields.index('founded_year') if 'founded_year' in fields else 0, format_func=field_label)
            y = b.selectbox('Eje vertical', fields, index=fields.index('capital_raised_musd') if 'capital_raised_musd' in fields else 1, format_func=field_label)
            log_y = c3.checkbox('Escala logarítmica en el eje vertical', value=True)
            st.caption('Se muestra el mayor valor registrado por empresa. Las fechas pueden variar; no es una serie temporal.')
            values = rows(db, 'SELECT e.name,e.segment,f.field,f.value,f.unit,f.as_of FROM facts f JOIN entities e ON e.id=f.entity_id '
                              f"WHERE f.{VISIBLE.replace(' review', ' f.review')} AND f.field IN (?,?)", (x, y))
            frame = pd.DataFrame(values)
            for selected_field in dict.fromkeys((x, y)):
                units = sorted(frame.loc[frame['field'] == selected_field, 'unit'].fillna('sin unidad').unique())
                chosen_unit = st.selectbox('Unidad para ' + field_label(selected_field), units, key='compare_unit_' + selected_field, format_func=unit_label)
                frame = frame[(frame['field'] != selected_field) | (frame['unit'].fillna('sin unidad') == chosen_unit)]
            frame['value'] = pd.to_numeric(frame['value'], errors='coerce')
            pivot = frame.pivot_table(index=['name', 'segment'], columns='field', values='value', aggfunc='max').reset_index()
            shown = pivot.dropna(subset=[x, y]) if x in pivot and y in pivot else pivot.iloc[0:0]
            if len(shown):
                shown = shown.assign(segment=shown['segment'].map(seg_label))
                fig = px.scatter(shown, x=x, y=y, color='segment', hover_name='name', text='name', log_y=log_y,
                                 labels={x: field_label(x), y: field_label(y), 'segment': 'Segmento', 'name': 'Empresa'})
                fig.update_traces(textposition='top center')
                st.plotly_chart(fig, width='stretch')
            missing = sorted({e['name'] for e in entities} - set(shown['name'] if len(shown) else []))
            st.caption(f'{len(shown)} empresas con ambos datos. Sin dato para alguno de los dos ejes: {len(missing)}.')
        else:
            st.write('No hay suficientes cifras comparables.')

    elif page == 'Revisión':
        heading('Volver a la fuente.', 'Revisa qué sostiene cada cifra y decide qué entra al archivo.', 'Revisión de evidencia')
        st.caption('Aprobar registra tu revisión y conserva el resultado del verificador. Una cifra aislada en la página o un cálculo pendiente no entran al mapa ni a las respuestas.')
        if st.button('Clasificar veredictos pendientes', disabled=not ready(show_message=False)) and ready():
            try:
                st.success(f'{fill_verdict_classes(db)} veredictos clasificados')
            except Exception as exc:
                st.error(f'No se pudo clasificar: {exc}')
        for row in rows(db, "SELECT e.name,g.* FROM grid g JOIN entities e ON e.id=g.entity_id WHERE g.review!='rejected' ORDER BY e.name"):
            with st.expander('Veredicto: ' + row['name']):
                st.write(row['verdict'] or 'sin dato')
                choice = st.selectbox('Clase', list(CLASSES), index=list(CLASSES).index(row['verdict_class']) if row['verdict_class'] in CLASSES else 3, key='class_' + str(row['entity_id']))
                if st.button('Guardar clase', key='save_class_' + str(row['entity_id'])):
                    db.execute('UPDATE grid SET verdict_class=? WHERE entity_id=?', (choice, row['entity_id']))
                    db.commit()
                    st.rerun()
        source_filter = st.selectbox('Vigencia de fuente', ['Todas', 'Antigua', 'Fuente caída'])
        a, b = st.columns(2)
        if a.button('Volver a verificar lo que falló'):
            with st.spinner('Abriendo fuentes'):
                db.execute("UPDATE facts SET verification='unverified' WHERE verification IN ('quote_not_found','number_not_in_quote','fetch_failed','number_on_page')")
                n = verify(db, pending=True, refresh=True)
            st.success(f'{n} fuentes revisadas')
        if b.button('Aprobar todo lo verificado'):
            for t in ('facts', 'voices'):
                db.execute(f"UPDATE {t} SET review='approved' WHERE review='pending' AND verification IN ('verified','internal_source')")
            db.commit()
            st.rerun()
        status = st.multiselect('Estado de verificación', list(STATUS), default=['quote_not_found', 'number_not_in_quote', 'fetch_failed', 'number_on_page', 'derived'],
                                format_func=STATUS.get)
        items = rows(db, f"SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id WHERE f.review!='rejected' "
                         f"AND f.verification IN ({','.join('?' * len(status))}) ORDER BY e.name LIMIT 200", tuple(status)) if status and source_filter == 'Todas' else rows(db, "SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id WHERE f.review!='rejected' ORDER BY e.name LIMIT 500")
        if source_filter == 'Antigua':
            from datetime import datetime, timedelta, timezone
            cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec='seconds')
            items = [f for f in items if not f['verified_at'] or f['verified_at'] < cutoff]
        elif source_filter == 'Fuente caída':
            items = [f for f in items if f['fetch_failed_at'] or f['verification'] == 'fetch_failed']
        st.subheader(f'{len(items)} cifras')
        for f in items:
            cols = st.columns([6, 1, 1])
            with cols[0]:
                review = {'pending': 'pendiente', 'approved': 'aprobada', 'rejected': 'rechazada'}.get(f['review'], f['review'])
                st.markdown(f"**{f['name'] or seg_label(f['segment'])}** · {fact_label(f)} · *{STATUS.get(f['verification'])}* · {review}")
                st.caption(f"“{f['quote'] or ''}” {f['url'] or ''}")
            if cols[1].button('Aprobar', key=f"ok{f['id']}"):
                db.execute("UPDATE facts SET review='approved' WHERE id=?", (f['id'],))
                db.commit()
                st.rerun()
            if cols[2].button('Rechazar', key=f"no{f['id']}"):
                db.execute("UPDATE facts SET review='rejected' WHERE id=?", (f['id'],))
                db.commit()
                st.rerun()

    elif page == 'Trabajos':
        eyebrow('Archivo de investigación')
        jobs = rows(db, 'SELECT * FROM jobs ORDER BY started DESC')
        if not jobs:
            heading('La próxima pregunta empieza aquí.', 'Las consultas y las investigaciones quedarán guardadas en este espacio.')
        else:
            by_id = {j['id']: j for j in jobs}
            labels = {j['id']: f"{i + 1:02d} · {j['prompt'][:90]} · {JOB_STATUS.get(j['status'], j['status'])}"
                      for i, j in enumerate(jobs)}
            picker, refresh = st.columns([6, 1])
            with picker:
                selected = st.selectbox('Seleccionar trabajo', list(by_id), key='selected_job',
                                        format_func=labels.get)
            with refresh:
                st.caption('Archivo')
                if st.button('Actualizar'):
                    st.rerun()
            job = by_id[selected]
            result = json.loads(job['result_json'] or '{}')
            heading(job['prompt'])
            job_stamp(job)
            article, rail = st.columns([2.4, 1], gap='large')
            with rail, st.container(key='job_rail'):
                eyebrow('Ficha del trabajo')
                st.subheader('Alcance y fuentes')
                names = (result.get('plan') or {}).get('entities', [])
                if names:
                    for name in names:
                        st.write(name)
                    st.caption('Muestra investigada. No representa todo el mercado.')
                cited = cited_fact_ids(result.get('answer') or result.get('summary') or '')
                coverage([('evidencias citadas', len(cited)), ('pasos previos', len(job_chain(db, selected)) - 1)])
                text = result.get('answer') or result.get('summary')
                if text:
                    st.download_button('Descargar este resultado', '# ' + job['prompt'] + '\n\n' + text,
                                       file_name=f"atlas_job_{selected}.md", width='stretch')
                if job['kind'] == 'research' and job['status'] == 'done':
                    with st.expander('Actualizar el resumen'):
                        st.caption('Vuelve a redactar usando la evidencia de este trabajo.')
                        if st.button('Regenerar resumen con su evidencia', disabled=not ready(show_message=False)) and ready():
                            try:
                                with st.spinner('Preparando resumen'):
                                    refreshed = refresh_job_summary(db, selected)
                                if refreshed.get('preserved_previous'):
                                    show_result(db, refreshed)
                                else:
                                    st.rerun()
                            except Exception as exc:
                                st.error(f'No se pudo regenerar: {exc}')
                children = [j for j in jobs if j['parent_job_id'] == selected]
                if children:
                    st.divider()
                    st.subheader('Desde esta investigación')
                    for child in children:
                        if st.button(child['prompt'] + ' · ' + JOB_STATUS.get(child['status'], child['status']), key='child_' + child['id']):
                            open_job(child['id'])
            with article, st.container(key='job_reading'):
                chain = job_chain(db, selected)
                if len(chain) > 1:
                    with st.expander('Recorrido de la conversación'):
                        for previous in chain[:-1]:
                            st.markdown('**' + previous['prompt'] + '**')
                            show_result(db, json.loads(previous['result_json'] or '{}'))
                            if st.button('Abrir este paso', key='ancestor_' + previous['id']):
                                open_job(previous['id'])
                if job['kind'] == 'research' and job['status'] == 'done' and result.get('summary_version', 0) < 2:
                    st.warning('Resumen anterior: usa «Actualizar el resumen» para limitarlo a la evidencia del trabajo.')
                if job['status'] == 'running':
                    st.info('La investigación está en curso. Puedes volver después: el resultado se guarda aquí.')
                elif job['status'] == 'failed':
                    st.warning('Este trabajo no pudo completarse. El registro técnico conserva el motivo.')
                elif job['kind'] == 'evaluation':
                    if st.button('Abrir evaluación y evidencia'):
                        st.session_state['selected_evaluation'] = result['evaluation']
                        st.session_state['_open_view'] = 'Evaluar idea'
                        st.rerun()
                else:
                    show_result(db, result)
                if job['status'] == 'done' and job['kind'] != 'evaluation':
                    st.divider()
                    continue_job(db, job)
                versions = rows(db, 'SELECT * FROM summary_versions WHERE job_id=? ORDER BY id DESC', (selected,))
                if versions:
                    with st.expander(f'Versiones del resumen ({len(versions)})'):
                        version = st.selectbox('Versión guardada', versions, format_func=lambda v: f"{v['id']} · {date_label(v['created_at'])}", key='summary_version_' + selected)
                        st.caption('Archivo de lecturas e intentos anteriores. No sustituye el resultado actual.')
                        show_result(db, json.loads(version['result_json'] or '{}'))
                with st.expander('Registro técnico y respuesta completa'):
                    st.caption(f"Motor: {job['backend']} · Identificador: {job['id']}")
                    st.code(job['log'] or 'sin registro')
                    st.json(result)

    elif page == 'Simulador':
        st.title('Simulador: economía unitaria de Agility')
        st.caption('Supuestos ilustrativos del S-4 de Agility Robotics.')
        a, b, c = st.columns(3)
        materials = a.slider('Costo de materiales', 30000, 150000, DEFAULTS['materials_cost'], 5000)
        rent = a.slider('Ingreso por renta, año 1', 25000, 200000, DEFAULTS['rent_revenue_year_1'], 1000)
        sale = b.slider('Precio de venta', 50000, 400000, DEFAULTS['sale_price'], 1000)
        deployment = b.slider('Costo propio de despliegue', 0, 50000, DEFAULTS['deployment_cost'], 1000)
        operating = c.slider('Costo propio de operación anual', 0, 50000, DEFAULTS['operating_cost_year'], 1000)
        years = c.slider('Años de contrato', 1, 5, DEFAULTS['contract_years'])
        values = {'materials_cost': materials, 'rent_revenue_year_1': rent, 'sale_price': sale,
                  'deployment_cost': deployment, 'operating_cost_year': operating, 'contract_years': years}
        yr, sell = first_year_cash(values)
        pay = payback_month(values)
        k1, k2, k3 = st.columns(3)
        k1.metric('Efectivo año 1, renta', f'${yr:,.0f}')
        k2.metric('Efectivo año 1, venta', f'${sell:,.0f}')
        k3.metric('Repago de renta', f'mes {pay}' if pay else 'sin repago')
        st.plotly_chart(build_cash_figure(values), width='stretch')

    elif page == 'Métodos':
        st.title('Métodos para comprar tiempo')
        methods = rows(db, 'SELECT m.id AS Núm, m.name AS Método, m.requires AS "Qué pide", '
                           'CASE m.no_capital WHEN 1 THEN "no" ELSE "sí" END AS "Pide capital", '
                           "(SELECT group_concat(e.name, ', ') FROM entity_methods em JOIN entities e ON e.id=em.entity_id WHERE em.method_id=m.id) AS Casos "
                           'FROM methods m ORDER BY m.id')
        st.dataframe(pd.DataFrame(methods).fillna(''), hide_index=True, width='stretch')

    elif page == 'Rentabilidad':
        st.title('Rentabilidad de Universal Robots')
        data = json.loads((ROOT / 'data/universal_robots.json').read_text())
        frame = pd.DataFrame(data['rows'], columns=data['columns'])
        st.caption('Cuentas anuales auditadas, registro danés, millones de coronas.')
        renamed = frame.rename(columns={'year': 'Año', 'revenue': 'Ingresos', 'net_result': 'Resultado neto'})
        st.plotly_chart(px.line(renamed, x='Año', y=[c for c in ('Ingresos', 'Resultado neto') if c in renamed]), width='stretch')
        st.dataframe(renamed, hide_index=True)
