"""Idea verdict, evidence disclosure and evaluation comparison board."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from atlas.i18n import localized_format, t, tr_data, display_frame, styled_frame

from atlas.ui.cloud import backend_select, ready

from atlas.interface import heading
from atlas.schemas import QUESTION_KEYS
from atlas.store import rows

COLORS = {'pass': '#3f7d5a', 'partial': '#d9a441', 'fail': '#b5523b', 'insufficient': '#c9c9bf'}
QUESTIONS = dict(zip(QUESTION_KEYS, ('Plazo', 'Venta repetida', 'Sustituto', 'Margen')))
EXAMPLES = ('visión sobre cámaras ya instaladas', 'operación humana mientras no hay autonomía',
            'servicios sobre herramienta abierta')


def legacy_markers(value):
    """Older stored evaluations use the Spanish missing-data marker inside their prose; show it in the UI language."""
    if isinstance(value, dict):
        return {k: legacy_markers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [legacy_markers(v) for v in value]
    if isinstance(value, str) and 'sin dato' in value:
        return value.replace('sin dato', t('sin dato'))
    return value


def no_data_marker(answer):
    """Older model answers start with the legacy Spanish missing-data marker; show it in the UI language."""
    for marker in ('sin dato', 'no_data'):
        if isinstance(answer, str) and answer.startswith(marker):
            return t('sin dato') + answer[len(marker):]
    return answer


def colored(frame, columns):
    return styled_frame(frame, COLORS, columns)


def show_evaluate(db, launch, show_fact, progress):
    heading(t('Evaluar idea'), t('Una idea, cuatro preguntas y la evidencia que permite juzgarla.'), t('Mesa de decisiones'))
    for example in EXAMPLES:
        if st.button(t(example)):
            st.session_state['evaluation_idea'] = t(example)
    idea = st.text_area(t('Idea en una frase'), key='evaluation_idea')
    backend = backend_select(t('Redactor de evaluación'), ['claude', 'codex', 'ollama'])
    if st.button(t('Evaluar idea'), type='primary', disabled=not idea.strip() or not ready(show_message=False)):
        launch(idea.strip(), backend)
    jobs = rows(db, "SELECT * FROM jobs WHERE kind='evaluation' ORDER BY started DESC LIMIT 10")
    for job in jobs:
        if job['status'] == 'running':
            label, fraction = progress(t(job['log']))
            st.progress(t(fraction), text=t(label + ': ' + job['prompt']))
        elif job['status'] == 'failed':
            st.error(t(t('Evaluación fallida: ') + job['prompt']))
            with st.expander(t('Detalle del error')):
                st.text(t(job['log']))
    if st.button(t('Actualizar evaluaciones')):
        st.rerun()
    history = rows(db, 'SELECT * FROM idea_evaluations ORDER BY id DESC')
    if not history:
        st.info(t('Aún no hay evaluaciones guardadas.'))
        return
    selected = st.selectbox(t('Abrir evaluación'), [h['id'] for h in history], key='selected_evaluation',
                             format_func=localized_format(lambda i: next((f'{h['idea']} · {h['created_at']}' for h in history if h['id'] == i))))
    record = next(h for h in history if h['id'] == selected)
    payload = json.loads(record['json'])
    data = legacy_markers(payload['output'])
    from atlas.sharing import job_for_evaluation
    from atlas.ui.share import decision
    job = job_for_evaluation(db, record['id'])
    if job:
        decision(db, job, 'evaluate')
    elif record.get('shared'):
        st.caption(t('Guardado en el archivo compartido: cualquiera que abra Atlas lo puede ver.'))
    with st.container(border=True):
        st.subheader(t(data['verdict_class']).upper())
        st.write(t(data['idea_restated']))
        st.write(t(tr_data(data['verdict'])))
    frame = pd.DataFrame([{'Pregunta': QUESTIONS[k], 'Respuesta': no_data_marker(q['answer']), 'Clase': q['verdict_class']}
                          for k, q in data['questions'].items()])
    st.dataframe(colored(frame, ['Clase']), hide_index=True, width='stretch')
    def evidence(ids):
        for fid in ids:
            fact = db.execute('SELECT * FROM facts WHERE id=?', (fid,)).fetchone()
            if fact:
                from atlas.store import VISIBLE
                visible = db.execute(f'SELECT 1 FROM facts WHERE id=? AND {VISIBLE}', (fid,)).fetchone()
                if visible:
                    show_fact(dict(fact))
                else:
                    st.warning(t(f'{t('La evidencia [f')}{t(fid)}{t('] ya no es visible. Reevalúa la idea.')}'))
    for key, question in data['questions'].items():
        with st.expander(t(t('Evidencia: ') + t(QUESTIONS[key]))):
            evidence(question['fact_ids'])
    st.subheader(t('Comparables'))
    for c in data['comparables']:
        with st.expander(t(c['name'])):
            st.write(t(c['why_comparable']))
            st.write(t(c['what_happened']))
            st.write(t(c['lesson']))
            evidence(c['fact_ids'])
    st.subheader(t('Método para comprar tiempo'))
    method = data['time_method']
    st.write(t(method['id'] + ': ' + method['why'] if method else t('Sin método sustentado.')))
    st.subheader(t('Criterios para descartar'))
    for criterion in data['kill_criteria']:
        st.write(t('• ' + criterion))
    st.subheader(t('Prueba más barata'))
    for i, step in enumerate(data['cheapest_test'], 1):
        st.write(t(f'{t(i)}. {t(step)}'))
    crowd = dict(data['crowding'])
    from atlas.codes import to_code
    crowd['layer'] = to_code('radar_layer', crowd['layer'])
    st.caption(t(f'{t('Radar, capa ')}{t(tr_data(crowd['layer']))}: {t(crowd['count'])}{t(' entradas. ')}' + ', '.join(crowd['names'])))
    if crowd['layer'] == 'unclassified':
        st.caption(t('Sin capa determinada; no se estima saturación.'))
    st.subheader(t('Lo que falta'))
    for missing in data['missing']:
        st.write(t(missing))
    if payload['guards']:
        st.warning(t('Hay advertencias que requieren revisión editorial.'))
        with st.expander(t('Advertencias y pasajes marcados')):
            st.json(payload['guards'])
    for column, label in (('docx_path', 'Descargar Word'), ('md_path', 'Descargar Markdown')):
        path = Path(record[column]) if record[column] else None
        if path and path.is_file():
            st.download_button(t(label), path.read_bytes(), file_name=path.name)
    st.subheader(t('Evaluaciones anteriores'))
    board = []
    for record in history:
        output = json.loads(record['json'])['output']
        board.append({'Idea': record['idea'], 'Fecha': record['created_at'],
                      **{QUESTIONS[k]: output['questions'][k]['verdict_class'] for k in QUESTION_KEYS},
                      'Veredicto': output['verdict_class']})
    st.dataframe(colored(pd.DataFrame(board), [*QUESTIONS.values(), 'Veredicto']), hide_index=True, width='stretch')
