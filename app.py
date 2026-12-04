"""Atlas: bilingual Streamlit interface.

Every page reads the same SQLite base. A fact appears only when its source checked out
(see atlas.store.VISIBLE); what failed verification stays visible in Review, never in the map.
"""
import sys as _sys

# Streamlit reruns app.py after a deploy but keeps imported modules; drop them when the package source changed.
_loaded = _sys.modules.get('atlas')
if _loaded is not None and (not hasattr(_loaded, 'source_stamp') or _loaded.LOADED_STAMP != _loaded.source_stamp()):
    for _name in [m for m in _sys.modules if m == 'atlas' or m.startswith('atlas.')]:
        del _sys.modules[_name]
from atlas.codes import to_code
import json
import os
import ast
import re
import threading
import uuid
from contextvars import copy_context
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import plotly.express as px
import streamlit as st
from atlas.i18n import localized_format, t, tr_data, display_frame, display_figure, styled_frame, quote_text, language, language_selector
import streamlit.components.v1 as components

from atlas.reproduce import bootstrap
from atlas import remote
from atlas.sharing import OWNER
from atlas.ui.share import decision
from atlas.ui.cloud import configure, backend_select, ready
from atlas.export import LABELS, export_map
from atlas.pipeline import ask as pipeline_ask, report, research, synthesize, refresh_job_summary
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

st.set_page_config(page_title='Atlas', layout='wide')
language_selector()
apply_style()

STATUS = {
    'verified': 'cita verificada', 'number_on_page': 'cifra en la página', 'derived': 'derivada',
    'internal_source': 'entregable', 'number_not_in_quote': 'la cita no trae la cifra',
    'quote_not_found': 'no aparece en la fuente', 'fetch_failed': 'fuente inaccesible', 'unverified': 'sin verificar',
}
LAYER_BLOCKS = [
    ('Registro auditado o folleto', ['filing']), ('Lo que dice la empresa', ['company']),
    ('Lo que reportan prensa y analistas', ['press', 'analyst']), ('Lo que ve quien lo opera', ['operator']),
    ('De las notas de investigación', ['research_notes']),
]
PAGES = ['Home', 'Requests', 'Radar', 'Overview', 'Report', 'Evaluate idea', 'People', 'Map', 'Company', 'Compare', 'Grid', 'Ask', 'Jobs', 'Review',
         'Methods', 'Simulator', 'Profitability']

if 'atlas_page' in st.query_params:
    st.query_params['atlas_page'] = to_code('page', st.query_params['atlas_page'])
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


def ask(*args, **kwargs):
    return pipeline_ask(*args, lang=language(), **kwargs)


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

try:
    for _name in ('TURSO_DATABASE_URL', 'TURSO_AUTH_TOKEN'):
        if _name in st.secrets:
            os.environ.setdefault(_name, str(st.secrets[_name]))
except Exception:  # no secrets file: local use without durable storage
    pass
bootstrap()
remote.restore()
runtime = configure()
st.session_state.setdefault('atlas_owner', uuid.uuid4().hex)
OWNER.set(st.session_state['atlas_owner'])  # launched jobs inherit it through copy_context()

with connect() as db:
    if db.execute('SELECT COUNT(*) FROM entities').fetchone()[0] == 0:
        import_legacy(db)
        import_inbox(db)

st.sidebar.markdown(t('<div class="atlas-brand"><div class="wordmark">Atlas<span>.</span></div><p>Observatorio de robótica</p></div>'), unsafe_allow_html=True)
if '_open_view' in st.session_state:  # navigation requested by a button, applied before the radio exists
    st.session_state['view'] = st.session_state.pop('_open_view')
if '_open_job' in st.session_state:
    st.session_state['selected_job'] = st.session_state.pop('_open_job')
    st.session_state['view'] = 'Jobs'
if '_open_company' in st.session_state:
    st.session_state['company'] = st.session_state.pop('_open_company')
    st.session_state['view'] = 'Company'
if '_open_person' in st.session_state:
    st.session_state['person'] = st.session_state.pop('_open_person')
    st.session_state['view'] = 'People'
# The request inbox and the evidence review desk are working tools of the local installation.
shown_pages = PAGES if runtime['budget'] is None else [p for p in PAGES if p not in ('Requests', 'Review')]
if st.session_state.get('view') not in shown_pages:
    st.session_state['view'] = 'Home'
page = st.sidebar.radio(t('Explorar y trabajar'), shown_pages, key='view', label_visibility='collapsed', format_func=localized_format())
# Keep the current place in the address so a reload lands on the same page, company, person or segment.
_qp = st.query_params
if _qp.get('atlas_page') != page:
    _qp['atlas_page'] = page
for _key, _param, _page in (('company', 'atlas_company', 'Company'), ('person', 'atlas_person', 'People'),
                            ('panorama_segment', 'atlas_segment', 'Overview'), ('selected_request', 'atlas_request', 'Requests')):
    _value = st.session_state.get(_key)
    if page == _page and _value:
        if _qp.get(_param) != str(_value):
            _qp[_param] = str(_value)
    elif _param in _qp:
        del _qp[_param]
if page != 'Map' and 'atlas_panel' in _qp:
    del _qp['atlas_panel']
st.sidebar.markdown(t('<div class="sidebar-foot"><strong>Quién paga y quién espera</strong>Un archivo de empresas, fuentes<br>y preguntas abiertas.</div>'), unsafe_allow_html=True)


def seg_label(s):
    translated = tr_data(s)
    return translated if translated != s else t(LABELS.get(s, s or 'sin segmento'))


def fact_label(f):
    return f"{field_label(f['field'])}: {fact_value(f)}"


def show_fact(f):
    with st.expander(t(f'[f{t(f['id'])}] {t(fact_label(f))} · {t(STATUS.get(f['verification'], f['verification']))}')):
        claim = tr_data(f['claim']) or ''
        if claim.startswith(f['field'] + ':'):
            claim = field_label(f['field']) + claim[len(f['field']):]
        st.write(t(claim))
        if f['quote']:
            st.caption(t(quote_text(f['quote'])))
        if f.get('derivation'):
            st.caption(t(t('Derivada: ') + tr_data(f['derivation'])))
        meta = ' · '.join(x for x in (tr_data(f['publisher']), f['published'], f['as_of'] and f'{t("dato a ")}{f["as_of"]}') if x)
        if meta:
            st.caption(t(meta))
        if str(f['url']).startswith('http'):
            st.link_button(t('Abrir fuente'), f['url'])
        elif re.search(r'(semana_\d+|MAPA)\.md', str(f['url'])):
            st.caption(t('Fuente: notas de investigación internas, no públicas'))
        elif f['url']:
            st.caption(t(t('Fuente: ') + f['url']))
        if f.get('fetch_failed_at'):
            st.warning(t(t('Fuente caída desde ') + date_label(f['fetch_failed_at'])))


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
    st.success(t('Investigación lanzada. El avance y el resultado quedan en Trabajos.'))


def launch_selected_research(action, *args, message='Investigación lanzada. Consulta el avance en Trabajos y actualiza la página.', **kwargs):
    def run_job():
        with connect() as job_db:
            try:
                action(job_db, *args, **kwargs)
            except Exception:
                pass  # The persistent research job records the error.
    context = copy_context()
    threading.Thread(target=lambda: context.run(run_job), daemon=True).start()
    st.success(t(message))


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
    launch_selected_research(evaluate, idea, backend, lang=language(), message='Evaluación en curso. Actualiza Evaluar idea para ver el avance y el documento.')


def launch_analysis(prompt, backend, segment=None, companies=None):
    if not ready(backend):
        return
    lang = language()
    def run_job():
        with connect() as job_db:
            try:
                analyze(job_db, prompt, backend, segment, companies, lang=lang)
            except Exception:
                pass
    context = copy_context()
    threading.Thread(target=lambda: context.run(run_job), daemon=True).start()
    st.success(t('Análisis en curso. El avance y el documento quedan en Informe y Trabajos.'))


ANALYSIS_STEPS = [('scope:', 'Definiendo qué empresas entran'), ('evidence:', 'Reuniendo la evidencia verificada'),
                  ('quality retry', 'Reescribiendo un borrador flojo'), ('writing complete', 'Revisando cada cifra contra su fuente'),
                  ('export complete', 'Listo')]


def analysis_progress(log_text):
    """Display a localized step and progress fraction from the job log."""
    done = [i for i, (marker, _) in enumerate(ANALYSIS_STEPS) if marker in (log_text or '')]
    step = max(done) if done else -1
    label = t(ANALYSIS_STEPS[step][1] if step >= 0 else 'Arrancando')
    facts = re.search(r'evidence: (\d+) facts', log_text or '')
    if facts and step <= 1:
        label += f' ({facts.group(1)} {t("cifras")})'
    return label, (step + 1) / len(ANALYSIS_STEPS)


def show_analysis(db, job):
    result = json.loads(job['result_json'] or '{}')
    if job['status'] == 'running':
        label, fraction = analysis_progress(job['log'])
        st.progress(t(min(fraction, 0.95)), text=t(label))
        st.caption(t('El documento aparece aquí al terminar. Usa Actualizar estado para ver el avance.'))
        return
    if job['status'] == 'failed':
        st.error(t((job['log'] or '').strip().split('\n')[-1]))
        return
    path = Path(result.get('markdown', ''))
    if not path.is_file():
        st.warning(t('No se encontró el documento guardado.'))
        return
    if result.get('guards'):
        st.warning(t('Revisión editorial pendiente: hay pasajes marcados en el documento.'))
        with st.expander(t('Pasajes marcados para revisión')):
            raw = json.loads(Path(result['json']).read_text())['output']
            for location, errors in result['guards'].items():
                st.markdown(t('**' + location + '**'))
                st.code(json.dumps(errors, ensure_ascii=False))
                try:
                    section, index = ast.literal_eval(location)
                    if section in ('title', 'deck'): passage = raw[section]
                    elif section in ('opening', 'missing', 'questions'): passage = raw[section][index]
                    else:
                        kind, number = section.split('.')
                        if kind == 'heading':
                            st.write(t(raw['parts'][int(number)]['heading']))
                            continue
                        node = raw[kind][int(number)]
                        passage = node['paragraphs'][index] if kind == 'parts' else node[index]
                    st.write(t(passage))
                except (ValueError, KeyError, TypeError, SyntaxError, NameError):
                    pass
    st.markdown(t(path.read_text()))
    for fid in sorted(cited_fact_ids(Path(result['cited_markdown']).read_text())):  # also [f12, f13]
        fact = db.execute(f'SELECT * FROM facts WHERE id=? AND {VISIBLE}', (int(fid),)).fetchone()
        if fact:
            show_fact(dict(fact))
    cols = st.columns(3)
    for col, label, key in zip(cols, ('Descargar Markdown', 'Descargar Word', 'Descargar con citas'), ('markdown', 'docx', 'cited_markdown')):
        file = result.get(key)
        if file and Path(file).is_file():
            col.download_button(t(label), Path(file).read_bytes(), file_name=Path(file).name, key=job['id'] + key)
    decision(db, job, 'report')


def show_result(db, result):
    text = result.get('answer') or result.get('summary')
    if not text:
        st.info(t('Todavía no hay un resultado para leer.'))
        return
    if result.get('unsupported_numbers') or result.get('unsupported_citations') or result.get('missing_citations'):
        st.warning(t('Borrador por revisar: hay cifras o citas que no pasaron el control automático.'))
    if result.get('preserved_previous'):
        st.info(t('Se conserva la lectura anterior. Este intento queda en el historial de versiones.'))
    if result.get('failed_entities'):
        st.warning(t(t('Investigación parcial. No se completaron: ') + ', '.join(result['failed_entities'])))
    ids = sorted(cited_fact_ids(text))
    visible_ids = {f['id'] for f in rows(db, f'SELECT id FROM facts WHERE {VISIBLE}')}
    stale = sorted(set(ids) - visible_ids)
    if stale:
        st.warning(t(t('Esta lectura cita evidencia que ahora requiere revisión: ') + ', '.join((f'[f{i}]' for i in stale)) + t('. Consulta sus fuentes antes de usar la conclusión.')))
    st.markdown(t(text))
    if ids:
        with st.expander(t(f'{t('Consultar evidencia citada (')}{t(len(ids))})')):
            for fid in ids:
                f = db.execute('SELECT * FROM facts WHERE id=?', (fid,)).fetchone()
                if f:
                    show_fact(dict(f))


def continue_job(db, job):
    st.subheader(t('Continuar desde este trabajo'))
    st.caption(t('La consulta conserva el contexto y la evidencia de esta conversación. Ampliar busca fuentes nuevas y guarda un trabajo enlazado al anterior.'))
    with st.form('continue_' + job['id']):
        question = st.text_area(t('Siguiente pregunta o ampliación'),
                                placeholder=t('¿Cuál tiene evidencia de clientes industriales? ¿Qué falta para comparar costos?'))
        backend = backend_select(t('Investigador para ampliar'), ['codex', 'claude', 'agy'], web=True)
        a, b = st.columns(2)
        local = a.form_submit_button(t('Preguntar sobre este trabajo'), disabled=not ready(show_message=False), type='primary')
        web = b.form_submit_button(t('Ampliar investigación en la web'), disabled=not ready(backend, web=True, show_message=False))
    if (local or web) and not question.strip():
        st.info(t('Escribe qué quieres preguntar o ampliar.'))
    elif local and ready():
        try:
            with st.spinner(t('Consultando la evidencia de este trabajo')):
                result = ask(db, question, parent_job_id=job['id'])
            open_job(result['job'])
        except Exception as exc:
            st.error(t(f'{t('No se pudo responder: ')}{t(exc)}'))
    elif web:
        launch_research(question, backend, job['id'])


with connect() as db:
    counts = archive_counts(db, database_mtime(db))
    entities = counts['entities']
    segments = sorted({e['segment'] for e in entities}, key=lambda s: (s != 'computer vision', seg_label(s)))
    total, visible, literal, flagged, running = (counts[k] for k in ('total', 'visible', 'literal', 'flagged', 'running'))
    masthead(page, len(entities), len(segments))
    with st.sidebar.expander(t('Estado del archivo')):
        st.caption(t(f'{t(visible)}{t(' registros visibles de ')}{t(total)}\n\n{t(literal)}{t(' con cita literal\n\n')}{t(flagged)}{t(' por revisar\n\n')}{t(running)}{t(' trabajos en curso')}'))

    if page == 'Home':
        show_home(db, entities, segments, counts['numeric'], show_result, show_fact, ask, open_job)

    elif page == 'Requests':
        show_requests(db, launch_request_research)

    elif page == 'Radar':
        show_radar(db, launch_radar_research)

    elif page == 'Evaluate idea':
        show_evaluate(db, launch_evaluation, show_fact, analysis_progress)

    elif page == 'Report':
        heading(t('Informe'), t('Un análisis de la evidencia verificada, con la rejilla aplicada.'), t('Mesa de escritura'))
        request = st.text_area(t('Pedido de análisis'), placeholder=t('Dame un análisis sobre cuadrúpedos'))
        a, b = st.columns(2)
        segment = a.selectbox(t('Segmento opcional'), ['Automático'] + segments, format_func=localized_format(lambda s: s if s == 'Automático' else seg_label(s)))
        backend = backend_select(t('Redactor'), ['claude', 'codex', 'ollama'], container=b)
        if st.button(t('Escribir análisis'), disabled=not ready(show_message=False), type='primary') and request.strip():
            launch_analysis(request.strip(), backend, None if segment == 'Automático' else segment)
        history = rows(db, "SELECT * FROM jobs WHERE kind='analysis' ORDER BY started DESC LIMIT 30")
        if history:
            st.markdown(t('#### Análisis anteriores'))
            chosen = st.selectbox(t('Seleccionar informe'), [j['id'] for j in history],
                                  format_func=localized_format(lambda x: next((j['prompt'] + ' · ' + JOB_STATUS.get(j['status'], j['status']) for j in history if j['id'] == x))))
            if st.button(t('Actualizar estado')):
                st.rerun()
            show_analysis(db, next(j for j in history if j['id'] == chosen))

    elif page == 'People':
        show_people(db, show_fact)

    elif page == 'Ask':
        heading(t('Abrir una investigación.'), t('Consulta lo que sabemos o empieza una investigación con fuentes nuevas.'),
                t('Mesa de investigación'))
        prompt = st.text_area(t('Pregunta o pedido'), key='question',
                              placeholder=t('Escribe tu pregunta o el tema que quieres investigar'))
        with st.expander(t('Opciones de investigación')):
            backend = backend_select(t('Investigador web'), ['codex', 'claude', 'agy'], web=True)
            st.caption(t('Las consultas a la base usan el modelo disponible. El investigador web busca evidencia nueva y guarda el resultado en Trabajos.'))
        b1, b2, b3 = st.columns(3)
        if b1.button(t('Responder con la base'), disabled=not ready(show_message=False), type='primary') and prompt.strip() and ready():
            with st.spinner(t('Consultando la base')):
                try:
                    result = ask(db, prompt)
                    st.session_state.setdefault('history', []).insert(0, (prompt, result['answer'], result['unsupported_numbers']))
                except Exception as exc:
                    st.error(t(f'{t('No se pudo responder: ')}{t(exc)}'))
        if b2.button(t('Investigar en la web'), disabled=not ready(backend, web=True, show_message=False)) and prompt.strip():
            launch_research(prompt, backend)
        if b3.button(t('Actualizar')):
            st.rerun()
        st.caption(t('Con la base: consulta la evidencia guardada. En la web: amplía el archivo con fuentes nuevas.'))
        recent = rows(db, "SELECT * FROM jobs WHERE kind='research' AND status='done' ORDER BY started DESC LIMIT 3")
        if recent and not st.session_state.get('history'):
            st.divider()
            eyebrow(t('Retomar una investigación'))
            for job in recent:
                if st.button(t(job['prompt']), key='recent_' + job['id'], type='tertiary'):
                    open_job(job['id'])
                st.caption(t(date_label(job['started'])))
        for question, answer_text, bad in st.session_state.get('history', []):
            st.markdown(t(f'**{t(question)}**'))
            st.write(t(answer_text))
            if bad:
                st.warning(t(t('Cifras sin respaldo en los hechos citados: ') + ', '.join(bad)))
            for fid in sorted(set(re.findall(r'\[f(\d+)\]', answer_text)), key=int):
                f = db.execute('SELECT * FROM facts WHERE id=?', (fid,)).fetchone()
                if f:
                    show_fact(dict(f))
            st.divider()
        jobs = rows(db, "SELECT id,prompt,backend,started,log FROM jobs WHERE status='running' AND kind='research' ORDER BY started DESC")
        for j in jobs:
            st.info(t(f'{t('En curso (')}{t(j['backend'])}): {t(j['prompt'])}'))
            st.code((j['log'] or '').strip()[-1500:] or 'arrancando')

    elif page == 'Map':
        heading(t('Las relaciones del sector.'), t('Explora empresas, personas, eventos y compradores. Selecciona un nodo para abrir su evidencia.'), t('Mapa de robótica'))
        if st.button(t('Enfocar panel IROS'), key='map_iros'):
            st.session_state['map_panel'] = True
        with TemporaryDirectory() as tmp:
            map_path = Path(tmp) / 'atlas_mapa.html'
            export_map(db, map_path, lang=language())
            html = map_path.read_text()
        if st.session_state.get('map_panel'):
            html = html.replace("if (params.get('panel') === 'iros') focusPanel();", "focusPanel();")
        components.html(html, height=740, scrolling=False)
        st.download_button(t('Descargar mapa sin conexión'), html, file_name='atlas_mapa.html', mime='text/html')

    elif page == 'Overview':
        selector, _ = st.columns([1, 2])
        with selector:
            segment = st.selectbox(t('Segmento'), segments, format_func=localized_format(seg_label), key='panorama_segment')
        heading(t(seg_label(segment)), t('Quién compra, qué se vende y qué falta demostrar.'), t('Panorama del sector'))
        members = [e for e in entities if e['segment'] == segment]
        segment_rows = rows(db, 'SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id '
                               'WHERE COALESCE(e.segment,f.segment)=?', (segment,))
        segment_good = [f for f in segment_rows if f['verification'] in GOOD_VERIFICATION and f['review'] != 'rejected']
        gaps = rows(db, 'SELECT DISTINCT text FROM gaps WHERE segment=?', (segment,))
        reading, rail = st.columns([2.4, 1], gap='large')
        with rail, st.container(key='panorama_rail'):
            eyebrow(t('En este segmento'))
            coverage([(t('empresas'), len(members)), (t('evidencias visibles'), len(segment_good))])
            literal_count = sum(f['verification'] == 'verified' for f in segment_good)
            st.caption(t(f'{t(literal_count)}{t(' con cita literal. Las cifras conservan la fecha y el contexto de su fuente.')}'))
            st.divider()
            st.subheader(t('Seguir investigando'))
            related_jobs = [j for j in rows(db, "SELECT * FROM jobs WHERE kind='research' AND status='done' ORDER BY started DESC")
                            if segment_for_job(db, j['id']) == segment]
            if related_jobs:
                choices = {j['id']: j for j in related_jobs}
                labels = {j['id']: f"{i + 1:02d} · {j['prompt']}" for i, j in enumerate(related_jobs)}
                chosen = st.selectbox(t('Investigaciones para leer o ampliar'), list(choices),
                                       format_func=localized_format(labels.get))
                st.caption(t(date_label(choices[chosen]['started'])))
                if st.button(t('Abrir trabajo y continuar'), type='primary'):
                    open_job(chosen)
            else:
                st.caption(t('Todavía no hay una investigación completa de este segmento.'))
            st.divider()
            with st.expander(t('Actualizar esta lectura')):
                st.caption(t('Genera una nueva síntesis a partir de la evidencia guardada en este segmento.'))
                if st.button(t('Generar o actualizar síntesis con la base'), disabled=not ready(show_message=False), key='summarize_segment') and ready():
                    try:
                        with st.spinner(t('Resumiendo la evidencia del segmento')):
                            result = synthesize(db, segment, lang=language())
                        if result['unsupported_numbers'] or result['unsupported_citations'] or result.get('missing_citations'):
                            st.warning(t('La nueva síntesis necesita revisión. Se conserva la última versión publicada.'))
                            show_result(db, result)
                    except Exception as exc:
                        st.error(t(f'{t('No se pudo actualizar la síntesis: ')}{t(exc)}'))
            st.download_button(t('Descargar reporte'), report(db, segment, language()), file_name=f'atlas_{segment}.md', width='stretch')
        with reading, st.container(key='reading'):
            overview, companies_tab, sources_tab, gaps_tab = st.tabs(t([t('Lectura'), t('Empresas'), t('Evidencia'), t('Preguntas abiertas')]))
            with overview:
                summary = db.execute("SELECT summary FROM segment_summaries WHERE segment=? AND origin='synthesis'", (segment,)).fetchone()
                if summary:
                    show_result(db, {'summary': summary['summary']})
                else:
                    st.subheader(t('Una lectura todavía por construir.'))
                    st.write(t('Ya puedes explorar las empresas y sus fuentes. Cuando haya evidencia suficiente, usa «Actualizar esta lectura» para preparar la síntesis del segmento.'))
                drafts = rows(db, "SELECT summary,origin FROM segment_summaries WHERE segment=? AND origin!='synthesis'", (segment,))
                if drafts:
                    with st.expander(t('Notas originales del investigador')):
                        for draft in drafts:
                            st.markdown(t(draft['summary']))
                            st.divider()
            with companies_tab:
                for e in members:
                    name_col, count_col = st.columns([4, 1])
                    with name_col:
                        if st.button(t(e['name']), key='company_' + str(e['id']), type='tertiary'):
                            st.session_state['_open_company'] = e['name']
                            st.rerun()
                    fs = [f for f in segment_good if f['entity_id'] == e['id']]
                    count_col.caption(t(f'{t(len(fs))}{t(' evidencias')}'))
                    st.caption(t(' · '.join((x for x in (tr_data(e['country']), t(tr_data(e['status']))) if x))))
                    st.write(t(tr_data(e['who_pays']) or t('Comprador aún sin documentar.')))
                    st.divider()
            with sources_tab:
                st.caption(t('Cada registro mantiene su fuente, cita y estado de verificación.'))
                for f in segment_good:
                    show_fact(f)
                if not segment_good:
                    st.info(t('Todavía no hay evidencia que haya pasado la verificación.'))
                voices = rows(db, 'SELECT v.*,e.name FROM voices v LEFT JOIN entities e ON e.id=v.entity_id '
                                  f'WHERE (e.segment=? OR v.segment=?) AND v.{VISIBLE.replace(" review", " v.review")}', (segment, segment))
                if voices:
                    st.subheader(t('Voces de fuera'))
                    for v in voices:
                        st.markdown(t(f'**{t(v['name'] or tr_data(v['publisher']) or '')}** · {t(tr_data(v['layer']))}\n\n{t(tr_data(v['claim']))}{t(' [Fuente](')}{v['url']})'))
            with gaps_tab:
                if gaps:
                    for i, g in enumerate(gaps, 1):
                        st.markdown(t(f'**{t(i):02d}** · {t(tr_data(g['text']))}'))
                        st.divider()
                else:
                    st.caption(t('Aún no se han registrado preguntas abiertas.'))

    elif page == 'Grid':
        heading(t('La misma pregunta, empresa por empresa.'), t('Plazo, venta repetida, sustituto y margen.'), t('Rejilla de análisis'))
        segment = st.selectbox(t('Segmento'), ['Todos'] + segments, format_func=localized_format(lambda s: s if s == 'Todos' else seg_label(s)))
        verdict_filter = st.selectbox(t('Clase de veredicto'), ['Todas'] + list(CLASSES), format_func=localized_format())
        q = ("SELECT e.id,e.name AS Empresa,e.segment AS Segmento,g.q1_time AS Plazo,g.q2_repeat_sale AS 'Venta repetida',"
             "g.q3_substitute AS Sustituto,g.q4_margin AS Margen,g.verdict AS Veredicto,g.verdict_class AS Clase FROM entities e LEFT JOIN grid g ON g.entity_id=e.id "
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
            r['Clase'] = r['Clase'] if r['Clase'] in CLASSES else 'insufficient'
        df = pd.DataFrame(grid_rows).fillna('no_data')
        if 'Segmento' in df:
            df['Segmento'] = df['Segmento'].map(seg_label)
        for r in grid_rows:
            r['Clase'] = r['Clase'] if r['Clase'] in CLASSES else 'insufficient'
        if grid_rows:
            # One stacked bar per segment: how many companies pass, partially pass, fail or lack evidence.
            counts = pd.DataFrame([{'Segmento': seg_label(r['Segmento']), 'Clase': r['Clase']} for r in grid_rows])
            counts = counts.groupby(['Segmento', 'Clase']).size().reset_index(name='Empresas')
            order = counts.groupby('Segmento')['Empresas'].sum().sort_values().index.tolist()
            fig = px.bar(counts, y='Segmento', x='Empresas', color='Clase', orientation='h',
                         category_orders={'Clase': list(CLASSES), 'Segmento': order},
                         color_discrete_map={'pass': '#3f7d5a', 'partial': '#d9a441', 'fail': '#b5523b', 'insufficient': '#c9c9bf'})
            fig.update_layout(paper_bgcolor='#f6f4ee', plot_bgcolor='#f6f4ee', height=max(220, 34 * len(order) + 90),
                              margin=dict(l=10, r=10, t=10, b=10), legend_title_text='', legend_orientation='h',
                              legend_y=-0.15, xaxis_title='Empresas', yaxis_title='', bargap=0.35)
            st.plotly_chart(display_figure(fig), width='stretch')
            total = len(grid_rows)
            passed = sum(r['Clase'] == 'pass' for r in grid_rows)
            company = 'empresa' if total == 1 else 'empresas'
            st.caption(t(f'{passed} {t('de')} {total} {t(company)}{t(' pasan la rejilla')}.'))
        if not df.empty:
            class_colors = {'pass': '#d6eedf', 'partial': '#f9edc9', 'fail': '#f7d8d1', 'insufficient': '#e7e8e2'}
            styled = styled_frame(df.drop(columns=['id']), class_colors, ['Clase'], default='#e7e8e2')
            st.dataframe(styled, hide_index=True, width='stretch', height=600,
                         column_config={t(c): st.column_config.TextColumn(t(c), width='small', help=t('Abre la ficha para leer la respuesta completa')) for c in ('Plazo', 'Venta repetida', 'Sustituto', 'Margen')})
        if grid_rows:
            selected_grid = st.selectbox(t('Abrir respuestas de'), [r['Empresa'] for r in grid_rows], format_func=localized_format())
            item = next(r for r in grid_rows if r['Empresa'] == selected_grid)
            st.markdown(t(f'**{t(item['Clase'] or t('sin base'))}** · {t(tr_data(item['Veredicto']) or t('sin dato'))}'))
            for field in ('Plazo', 'Venta repetida', 'Sustituto', 'Margen'):
                st.write(t('**' + t(field) + '.** ' + (tr_data(item[field]) or t('sin dato'))))

    elif page == 'Company':
        eyebrow(t('Directorio de empresas'))
        profiles = entities
        selected_name = st.session_state.get('company')
        if selected_name and not any(e['name'] == selected_name for e in profiles):
            profiles = entities + rows(db, 'SELECT * FROM entities WHERE name=?', (selected_name,))
        names = [e['name'] for e in profiles]
        default = names.index('Unitree') if 'Unitree' in names else 0
        selected = st.selectbox(t('Empresa'), names, index=default if 'company' not in st.session_state else None, key='company', format_func=localized_format())
        e = next(x for x in profiles if x['name'] == selected)
        heading(t(selected))
        st.caption(t(' · '.join((x for x in (seg_label(e['segment']), t(tr_data(e['outcome'])), tr_data(e['country']), t(tr_data(e['status']))) if x))))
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
                    label = t('Pérdida' if loss else 'Utilidad') + (f" {f['as_of'][:4]}" if f['as_of'] else '')
                kpis.append((label, fact_value(f).lstrip('-'), f))
        if kpis:
            coverage([(label, value) for label, value, _ in kpis])
            with st.expander(t('Fuentes de los indicadores')):
                for _, _, f in kpis:
                    show_fact(f)
        else:
            st.caption(t('Todavía no hay indicadores financieros que hayan pasado la verificación.'))
        st.write(t(t('**Quién paga.** ') + (tr_data(e['who_pays']) or t('sin dato'))))
        if e['business_model']:
            st.write(t('**Modelo.** ') + tr_data(e['business_model']))
        g = db.execute('SELECT * FROM grid WHERE entity_id=?', (e['id'],)).fetchone()
        if g:
            st.markdown(t(f'{t('**Plazo que exige la unidad.** ')}{t(tr_data(g['q1_time']) or t('sin dato'))}{t('  \n**La venta se repite.** ')}{t(tr_data(g['q2_repeat_sale']) or t('sin dato'))}{t('  \n**Sustituto.** ')}{t(tr_data(g['q3_substitute']) or t('sin dato'))}{t('  \n**Margen.** ')}{t(tr_data(g['q4_margin']) or t('sin dato'))}{t('  \n**Veredicto.** ')}{t(tr_data(g['verdict']) or t('sin dato'))}'))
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
            st.markdown(t('#### Evolución de cifras verificadas'))
            for (measure, unit), points in timelines:
                frame = pd.DataFrame({'Año': [year for year, _ in points], 'Valor': [data[0] for _, data in points]})
                fig = px.line(frame, x='Año', y='Valor', markers=True)
                fig.update_layout(title=f'{field_label(measure)} · {unit_label(unit)}',
                                  paper_bgcolor='#f6f4ee', plot_bgcolor='#f6f4ee', height=290,
                                  margin=dict(l=15, r=15, t=48, b=15))
                st.plotly_chart(display_figure(fig), width='stretch')
                with st.expander(t('Fuentes de la serie')):
                    for _, (_, f) in points:
                        show_fact(f)
        people = list({r['other_id']: r for r in visible_relations(db, e['id']) if r['kind'] == 'person'}.values())
        if people:
            st.markdown(t('#### Personas vinculadas'))
            for person in people:
                if st.button(t(f'{person['name']} · {t(display_relation(person['type']))}'), key='company_person_' + str(person['other_id']), type='tertiary'):
                    st.session_state['_open_person'] = person['name']
                    st.rerun()
        for title, layers in LAYER_BLOCKS:
            fs = [f for f in good if f['layer'] in layers]
            vs = [v for v in voices if v['layer'] in layers and v['verification'] in GOOD_VERIFICATION and v['review'] != 'rejected']
            if not fs and not vs:
                continue
            st.markdown(t(f'#### {t(title)}'))
            for f in fs:
                show_fact(f)
            for v in vs:
                st.markdown(t(f'> {t(tr_data(v['claim']))}  \n> *{t(tr_data(v['publisher']) or '')}{t('* · [fuente](')}{v['url']})'))
        bad = [f for f in facts if f not in good]
        if bad:
            with st.expander(t(f'{t('Cifras que no pasaron la verificación (')}{t(len(bad))})')):
                for f in bad:
                    show_fact(f)
        products = rows(db, f'''SELECT name AS Producto, CASE WHEN price_fact_id IN (SELECT id FROM facts WHERE {VISIBLE}) THEN price_usd END AS "Precio USD",notes AS Notas FROM products WHERE entity_id=?''', (e['id'],))
        if products:
            st.markdown(t('#### Productos'))
            st.dataframe(display_frame(pd.DataFrame(products).astype(object).where(pd.DataFrame(products).notna(), 'no_data').astype(str)), hide_index=True)
        rel = rows(db, f'SELECT r.type AS Relación,t.name AS Con FROM relations r JOIN entities t ON t.id=r.target_entity WHERE r.source_entity=? AND (r.fact_id IS NULL OR r.fact_id IN (SELECT id FROM facts WHERE {VISIBLE}))', (e['id'],))
        if rel:
            st.markdown(t('#### Dueños, compras y socios'))
            st.dataframe(display_frame(pd.DataFrame([{'Relación': display_relation(r['Relación']), 'Con': r['Con']} for r in rel])), hide_index=True)
        gaps = rows(db, 'SELECT text FROM gaps WHERE entity_id=?', (e['id'],))
        for x in gaps:
            st.caption(t(t('No se encontró: ') + tr_data(x['text'])))

    elif page == 'Compare':
        heading(t('Poner los datos en perspectiva.'), t('Compara empresas a partir de cifras con fuente.'), t('Comparar'))
        picks = [('Universal Robots', 'Rethink Robotics'), ('Boston Dynamics', 'Unitree'),
                 ('ANYbotics', 'Deep Robotics')]
        labels = ['Elegir empresas'] + [' y '.join(p) for p in picks]
        quick = st.selectbox(t('Comparaciones frecuentes'), labels, format_func=localized_format())
        defaults = list(picks[labels.index(quick) - 1]) if quick != 'Elegir empresas' else []
        selected = st.multiselect(t('Empresas (2 a 4)'), [e['name'] for e in entities], default=[n for n in defaults if n in {e['name'] for e in entities}], max_selections=4, placeholder=t('Elige 2 a 4 empresas'), format_func=localized_format())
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
                st.markdown(t('#### Cifras alineadas por medida'))
                st.dataframe(display_frame(pd.DataFrame([{'Medida': label, **{name: values.get(name, 'no_data') for name in selected}}
                                           for label, values in measures.items()])), hide_index=True, width='stretch')
            cards = st.columns(len(selected))
            for col, name in zip(cards, selected):
                company = next(e for e in entities if e['name'] == name)
                with col, st.container(border=True):
                    st.subheader(t(name))
                    st.caption(t(seg_label(company['segment']) + ' · ' + (t(tr_data(company['outcome'])) or t('sin dato'))))
                    grid = db.execute("SELECT * FROM grid WHERE entity_id=? AND review!='rejected'", (company['id'],)).fetchone()
                    if grid:
                        for label, key in (('Plazo', 'q1_time'), ('Venta repetida', 'q2_repeat_sale'), ('Sustituto', 'q3_substitute'), ('Margen', 'q4_margin'), ('Veredicto', 'verdict')):
                            st.markdown(t('**' + t(label) + '.** ' + (tr_data(grid[key]) or t('sin dato'))))
                    methods = rows(db, 'SELECT m.name FROM entity_methods em JOIN methods m ON m.id=em.method_id WHERE em.entity_id=?', (company['id'],))
                    st.write(t(t('**Método.** ') + ', '.join((tr_data(m['name']) for m in methods)) if methods else t('**Método.** sin dato')))
                    people = [r['name'] for r in visible_relations(db, company['id']) if r['kind'] == 'person']
                    st.write(t(t('**Personas.** ') + (', '.join(people) if people else t('sin dato'))))
                    for fact in rows(db, f'SELECT * FROM facts WHERE entity_id=? AND {VISIBLE} ORDER BY field,as_of', (company['id'],)):
                        show_fact(fact)
            if st.button(t('Escribir comparación'), disabled=not ready(show_message=False)):
                launch_analysis('Comparar ' + ' y '.join(selected), 'gemini' if runtime['budget'] is not None else 'claude', companies=selected)
        st.divider()
        fields = [r['field'] for r in rows(db, f"SELECT field,COUNT(DISTINCT entity_id) n FROM facts WHERE entity_id IS NOT NULL AND {VISIBLE} GROUP BY field HAVING n>=3 ORDER BY n DESC")]
        if len(fields) > 1:
            a, b, c3 = st.columns(3)
            x = a.selectbox(t('Eje horizontal'), fields, index=fields.index('founded_year') if 'founded_year' in fields else 0, format_func=localized_format(field_label))
            y = b.selectbox(t('Eje vertical'), fields, index=fields.index('capital_raised_musd') if 'capital_raised_musd' in fields else 1, format_func=localized_format(field_label))
            log_y = c3.checkbox(t('Escala logarítmica en el eje vertical'), value=True)
            st.caption(t('Se muestra el mayor valor registrado por empresa. Las fechas pueden variar; no es una serie temporal.'))
            values = rows(db, 'SELECT e.name,e.segment,f.field,f.value,f.unit,f.as_of FROM facts f JOIN entities e ON e.id=f.entity_id '
                              f"WHERE f.{VISIBLE.replace(' review', ' f.review')} AND f.field IN (?,?)", (x, y))
            frame = pd.DataFrame(values)
            for selected_field in dict.fromkeys((x, y)):
                units = sorted(frame.loc[frame['field'] == selected_field, 'unit'].fillna('sin unidad').unique())
                chosen_unit = st.selectbox(t(t('Unidad para ') + field_label(selected_field)), units, key='compare_unit_' + selected_field, format_func=localized_format(unit_label))
                frame = frame[(frame['field'] != selected_field) | (frame['unit'].fillna('sin unidad') == chosen_unit)]
            frame['value'] = pd.to_numeric(frame['value'], errors='coerce')
            pivot = frame.pivot_table(index=['name', 'segment'], columns='field', values='value', aggfunc='max').reset_index()
            shown = pivot.dropna(subset=[x, y]) if x in pivot and y in pivot else pivot.iloc[0:0]
            if len(shown):
                shown = shown.assign(segment=shown['segment'].map(seg_label))
                fig = px.scatter(shown, x=x, y=y, color='segment', hover_name='name', text='name', log_y=log_y,
                                 labels={x: field_label(x), y: field_label(y), 'segment': 'Segmento', 'name': 'Empresa'})
                fig.update_traces(textposition='top center')
                st.plotly_chart(display_figure(fig), width='stretch')
            missing = sorted({e['name'] for e in entities} - set(shown['name'] if len(shown) else []))
            st.caption(t(f'{t(len(shown))}{t(' empresas con ambos datos. Sin dato para alguno de los dos ejes: ')}{t(len(missing))}.'))
        else:
            st.write(t('No hay suficientes cifras comparables.'))

    elif page == 'Review':
        heading(t('Volver a la fuente.'), t('Revisa qué sostiene cada cifra y decide qué entra al archivo.'), t('Revisión de evidencia'))
        st.caption(t('Aprobar registra tu revisión y conserva el resultado del verificador. Una cifra aislada en la página o un cálculo pendiente no entran al mapa ni a las respuestas.'))
        if st.button(t('Clasificar veredictos pendientes'), disabled=not ready(show_message=False)) and ready():
            try:
                st.success(t(f'{t(fill_verdict_classes(db))}{t(' veredictos clasificados')}'))
            except Exception as exc:
                st.error(t(f'{t('No se pudo clasificar: ')}{t(exc)}'))
        for row in rows(db, "SELECT e.name,g.* FROM grid g JOIN entities e ON e.id=g.entity_id WHERE g.review!='rejected' ORDER BY e.name"):
            with st.expander(t(t('Veredicto: ') + row['name'])):
                st.write(t(tr_data(row['verdict']) or t('sin dato')))
                choice = st.selectbox(t('Clase'), list(CLASSES), index=list(CLASSES).index(row['verdict_class']) if row['verdict_class'] in CLASSES else 3, key='class_' + str(row['entity_id']), format_func=localized_format())
                if st.button(t('Guardar clase'), key='save_class_' + str(row['entity_id'])):
                    db.execute('UPDATE grid SET verdict_class=? WHERE entity_id=?', (choice, row['entity_id']))
                    db.commit()
                    st.rerun()
        source_filter = st.selectbox(t('Vigencia de fuente'), ['Todas', 'Antigua', 'Fuente caída'], format_func=localized_format())
        a, b = st.columns(2)
        if a.button(t('Volver a verificar lo que falló')):
            with st.spinner(t('Abriendo fuentes')):
                db.execute("UPDATE facts SET verification='unverified' WHERE verification IN ('quote_not_found','number_not_in_quote','fetch_failed','number_on_page')")
                n = verify(db, pending=True, refresh=True)
            st.success(t(f'{t(n)}{t(' fuentes revisadas')}'))
        if b.button(t('Aprobar todo lo verificado')):
            for t in ('facts', 'voices'):
                db.execute(f"UPDATE {t} SET review='approved' WHERE review='pending' AND verification IN ('verified','internal_source')")
            db.commit()
            st.rerun()
        status = st.multiselect(t('Estado de verificación'), list(STATUS), default=['quote_not_found', 'number_not_in_quote', 'fetch_failed', 'number_on_page', 'derived'],
                                format_func=localized_format(STATUS.get))
        items = rows(db, f"SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id WHERE f.review!='rejected' "
                         f"AND f.verification IN ({','.join('?' * len(status))}) ORDER BY e.name LIMIT 200", tuple(status)) if status and source_filter == 'Todas' else rows(db, "SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id WHERE f.review!='rejected' ORDER BY e.name LIMIT 500")
        if source_filter == 'Antigua':
            from datetime import datetime, timedelta, timezone
            cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec='seconds')
            items = [f for f in items if not f['verified_at'] or f['verified_at'] < cutoff]
        elif source_filter == 'Fuente caída':
            items = [f for f in items if f['fetch_failed_at'] or f['verification'] == 'fetch_failed']
        st.subheader(t(f'{t(len(items))}{t(' cifras')}'))
        for f in items:
            cols = st.columns([6, 1, 1])
            with cols[0]:
                review = {'pending': 'pendiente', 'approved': 'aprobada', 'rejected': 'rechazada'}.get(f['review'], f['review'])
                st.markdown(t(f'**{t(f['name'] or seg_label(f['segment']))}** · {t(fact_label(f))} · *{t(STATUS.get(f['verification']))}* · {t(review)}'))
                st.caption(t(f'{quote_text(f['quote'] or '')} {t(f['url'] or '')}'))
            if cols[1].button(t('Aprobar'), key=f"ok{f['id']}"):
                db.execute("UPDATE facts SET review='approved' WHERE id=?", (f['id'],))
                db.commit()
                st.rerun()
            if cols[2].button(t('Rechazar'), key=f'{t('no')}{f['id']}'):
                db.execute("UPDATE facts SET review='rejected' WHERE id=?", (f['id'],))
                db.commit()
                st.rerun()

    elif page == 'Jobs':
        eyebrow(t('Archivo de investigación'))
        jobs = rows(db, 'SELECT * FROM jobs ORDER BY started DESC')
        if not jobs:
            heading(t('La próxima pregunta empieza aquí.'), t('Las consultas y las investigaciones quedarán guardadas en este espacio.'))
        else:
            by_id = {j['id']: j for j in jobs}
            labels = {j['id']: f"{i + 1:02d} · {j['prompt'][:90]} · {JOB_STATUS.get(j['status'], j['status'])}"
                      for i, j in enumerate(jobs)}
            picker, refresh = st.columns([6, 1])
            with picker:
                selected = st.selectbox(t('Seleccionar trabajo'), list(by_id), key='selected_job',
                                        format_func=localized_format(labels.get))
            with refresh:
                st.caption(t('Archivo'))
                if st.button(t('Actualizar')):
                    st.rerun()
            job = by_id[selected]
            result = json.loads(job['result_json'] or '{}')
            heading(t(job['prompt']))
            job_stamp(job)
            decision(db, job, 'jobs')
            article, rail = st.columns([2.4, 1], gap='large')
            with rail, st.container(key='job_rail'):
                eyebrow(t('Ficha del trabajo'))
                st.subheader(t('Alcance y fuentes'))
                names = (result.get('plan') or {}).get('entities', [])
                if names:
                    for name in names:
                        st.write(t(name))
                cited = cited_fact_ids(result.get('answer') or result.get('summary') or '')
                coverage([(t('evidencias citadas'), len(cited)), (t('pasos previos'), len(job_chain(db, selected)) - 1)])
                text = result.get('answer') or result.get('summary')
                if text:
                    st.download_button(t('Descargar este resultado'), '# ' + job['prompt'] + '\n\n' + text,
                                       file_name=f"atlas_job_{selected}.md", width='stretch')
                if job['kind'] == 'research' and job['status'] == 'done':
                    with st.expander(t('Actualizar el resumen')):
                        st.caption(t('Vuelve a redactar usando la evidencia de este trabajo.'))
                        if st.button(t('Regenerar resumen con su evidencia'), disabled=not ready(show_message=False)) and ready():
                            try:
                                with st.spinner(t('Preparando resumen')):
                                    refreshed = refresh_job_summary(db, selected, lang=language())
                                if refreshed.get('preserved_previous'):
                                    show_result(db, refreshed)
                                else:
                                    st.rerun()
                            except Exception as exc:
                                st.error(t(f'{t('No se pudo regenerar: ')}{t(exc)}'))
                children = [j for j in jobs if j['parent_job_id'] == selected]
                if children:
                    st.divider()
                    st.subheader(t('Desde esta investigación'))
                    for child in children:
                        if st.button(t(child['prompt'] + ' · ' + JOB_STATUS.get(child['status'], child['status'])), key='child_' + child['id']):
                            open_job(child['id'])
            with article, st.container(key='job_reading'):
                chain = job_chain(db, selected)
                if len(chain) > 1:
                    with st.expander(t('Recorrido de la conversación')):
                        for previous in chain[:-1]:
                            st.markdown(t('**' + previous['prompt'] + '**'))
                            show_result(db, json.loads(previous['result_json'] or '{}'))
                            if st.button(t('Abrir este paso'), key='ancestor_' + previous['id']):
                                open_job(previous['id'])
                if job['kind'] == 'research' and job['status'] == 'done' and result.get('summary_version', 0) < 2:
                    st.warning(t('Resumen anterior: usa «Actualizar el resumen» para limitarlo a la evidencia del trabajo.'))
                if job['status'] == 'running':
                    st.info(t('La investigación está en curso. Puedes volver después: el resultado se guarda aquí.'))
                elif job['status'] == 'failed':
                    st.warning(t('Este trabajo no pudo completarse. El registro técnico conserva el motivo.'))
                elif job['kind'] == 'evaluation':
                    if st.button(t('Abrir evaluación y evidencia')):
                        st.session_state['selected_evaluation'] = result['evaluation']
                        st.session_state['_open_view'] = 'Evaluate idea'
                        st.rerun()
                else:
                    show_result(db, result)
                if job['status'] == 'done' and job['kind'] != 'evaluation':
                    st.divider()
                    continue_job(db, job)
                versions = rows(db, 'SELECT * FROM summary_versions WHERE job_id=? ORDER BY id DESC', (selected,))
                if versions:
                    with st.expander(t(f'{t('Versiones del resumen (')}{t(len(versions))})')):
                        version = st.selectbox(t('Versión guardada'), versions, format_func=localized_format(lambda v: f'{v['id']} · {date_label(v['created_at'])}'), key='summary_version_' + selected)
                        show_result(db, json.loads(version['result_json'] or '{}'))
                with st.expander(t('Registro técnico y respuesta completa')):
                    st.caption(t(f'{t('Motor: ')}{t(job['backend'])}{t(' · Identificador: ')}{t(job['id'])}'))
                    st.code(job['log'] or 'sin registro')
                    st.json(result)

    elif page == 'Simulator':
        st.title(t('Simulador: economía unitaria de Agility'))
        st.caption(t('Supuestos ilustrativos del S-4 de Agility Robotics.'))
        a, b, c = st.columns(3)
        materials = a.slider(t('Costo de materiales'), 30000, 150000, DEFAULTS['materials_cost'], 5000)
        rent = a.slider(t('Ingreso por renta, año 1'), 25000, 200000, DEFAULTS['rent_revenue_year_1'], 1000)
        sale = b.slider(t('Precio de venta'), 50000, 400000, DEFAULTS['sale_price'], 1000)
        deployment = b.slider(t('Costo propio de despliegue'), 0, 50000, DEFAULTS['deployment_cost'], 1000)
        operating = c.slider(t('Costo propio de operación anual'), 0, 50000, DEFAULTS['operating_cost_year'], 1000)
        years = c.slider(t('Años de contrato'), 1, 5, DEFAULTS['contract_years'])
        values = {'materials_cost': materials, 'rent_revenue_year_1': rent, 'sale_price': sale,
                  'deployment_cost': deployment, 'operating_cost_year': operating, 'contract_years': years}
        yr, sell = first_year_cash(values)
        pay = payback_month(values)
        k1, k2, k3 = st.columns(3)
        k1.metric(t('Efectivo año 1, renta'), t(f'${t(yr):,.0f}'))
        k2.metric(t('Efectivo año 1, venta'), t(f'${t(sell):,.0f}'))
        k3.metric(t('Repago de renta'), t(f'{t('mes ')}{t(pay)}' if pay else t('sin repago')))
        st.plotly_chart(display_figure(build_cash_figure(values)), width='stretch')

    elif page == 'Methods':
        st.title(t('Métodos para comprar tiempo'))
        methods = rows(db, 'SELECT m.id AS "#", m.name AS Método, m.requires AS "Qué pide", '
                           'CASE m.no_capital WHEN 1 THEN "no" ELSE "sí" END AS "Pide capital", '
                           "(SELECT group_concat(e.name, ', ') FROM entity_methods em JOIN entities e ON e.id=em.entity_id WHERE em.method_id=m.id) AS Casos, "
                           'm.false_method AS falso FROM methods m ORDER BY m.id')
        real = [{k: v for k, v in m.items() if k != 'falso'} for m in methods if not m['falso']]
        st.table(display_frame(pd.DataFrame(real).fillna('').set_index('#')))
        for m in (m for m in methods if m['falso']):
            st.markdown(t(f"{t('**Falso método.** ')}{t(tr_data(m['Método']))} ({m['Casos'] or ''})"))

    elif page == 'Profitability':
        st.title(t('Rentabilidad de Universal Robots'))
        data = json.loads((ROOT / 'data/universal_robots.json').read_text())
        frame = pd.DataFrame(data['rows'], columns=data['columns'])
        st.caption(t('Cuentas anuales auditadas, registro danés, millones de coronas.'))
        renamed = frame.rename(columns={'year': 'Año', 'revenue': 'Ingresos', 'net_result': 'Resultado neto'})
        st.plotly_chart(display_figure(px.line(renamed, x='Año', y=[c for c in ('Ingresos', 'Resultado neto') if c in renamed])), width='stretch')
        st.dataframe(display_frame(renamed), hide_index=True)
