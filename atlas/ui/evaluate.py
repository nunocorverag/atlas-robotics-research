"""Idea verdict, evidence disclosure and evaluation comparison board."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from atlas.ui.cloud import backend_select, ready

from atlas.interface import heading
from atlas.schemas import QUESTION_KEYS
from atlas.store import rows

COLORS = {'pasa': '#3f7d5a', 'parcial': '#d9a441', 'no pasa': '#b5523b', 'sin base': '#c9c9bf'}
QUESTIONS = dict(zip(QUESTION_KEYS, ('Plazo', 'Venta repetida', 'Sustituto', 'Margen')))
EXAMPLES = ('visión sobre cámaras ya instaladas', 'operación humana mientras no hay autonomía',
            'servicios sobre herramienta abierta')


def colored(frame, columns):
    return frame.style.map(lambda x: 'background-color: ' + COLORS.get(x, '#ffffff'), subset=columns)


def show_evaluate(db, launch, show_fact, progress):
    heading('Evaluar idea', 'Una idea, cuatro preguntas y la evidencia que permite juzgarla.', 'Mesa de decisiones')
    for example in EXAMPLES:
        if st.button(example):
            st.session_state['evaluation_idea'] = example
    idea = st.text_area('Idea en una frase', key='evaluation_idea')
    backend = backend_select('Redactor de evaluación', ['claude', 'codex', 'ollama'])
    if st.button('Evaluar idea', type='primary', disabled=not idea.strip() or not ready(show_message=False)):
        launch(idea.strip(), backend)
    jobs = rows(db, "SELECT * FROM jobs WHERE kind='evaluation' ORDER BY started DESC LIMIT 10")
    for job in jobs:
        if job['status'] == 'running':
            label, fraction = progress(job['log'])
            st.progress(fraction, text=label + ': ' + job['prompt'])
        elif job['status'] == 'failed':
            st.error('Evaluación fallida: ' + job['prompt'])
            with st.expander('Detalle del error'):
                st.text(job['log'])
    if st.button('Actualizar evaluaciones'):
        st.rerun()
    history = rows(db, 'SELECT * FROM idea_evaluations ORDER BY id DESC')
    if not history:
        st.info('Aún no hay evaluaciones guardadas.')
        return
    selected = st.selectbox('Abrir evaluación', [h['id'] for h in history], key='selected_evaluation',
                             format_func=lambda i: next(f"{h['idea']} · {h['created_at']}" for h in history if h['id'] == i))
    record = next(h for h in history if h['id'] == selected)
    payload = json.loads(record['json'])
    data = payload['output']
    st.caption('Lectura automática: interpretaciones del redactor. Las citas verificadas se abren por separado.')
    with st.container(border=True):
        st.subheader(data['verdict_class'].upper())
        st.write(data['idea_restated'])
        st.write(data['verdict'])
    frame = pd.DataFrame([{'Pregunta': QUESTIONS[k], 'Respuesta': q['answer'], 'Clase': q['verdict_class']}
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
                    st.warning(f'La evidencia [f{fid}] ya no es visible. Reevalúa la idea.')
    for key, question in data['questions'].items():
        with st.expander('Evidencia: ' + QUESTIONS[key]):
            evidence(question['fact_ids'])
    st.subheader('Comparables')
    for c in data['comparables']:
        with st.expander(c['name']):
            st.write(c['why_comparable'])
            st.write(c['what_happened'])
            st.write(c['lesson'])
            evidence(c['fact_ids'])
    st.subheader('Método para comprar tiempo')
    method = data['time_method']
    st.write((method['id'] + ': ' + method['why']) if method else 'Sin método sustentado.')
    st.subheader('Criterios para descartar')
    for criterion in data['kill_criteria']:
        st.write('• ' + criterion)
    st.subheader('Prueba más barata')
    for i, step in enumerate(data['cheapest_test'], 1):
        st.write(f'{i}. {step}')
    crowd = data['crowding']
    st.caption(f"Radar, capa {crowd['layer']}: {crowd['count']} entradas. " + ', '.join(crowd['names']))
    if crowd['layer'] == 'sin_clasificar':
        st.caption('Sin capa determinada; no se estima saturación.')
    st.subheader('Lo que falta')
    for missing in data['missing']:
        st.write(missing)
    if payload['guards']:
        st.warning('Hay advertencias que requieren revisión editorial.')
        with st.expander('Advertencias y pasajes marcados'):
            st.json(payload['guards'])
    for column, label in (('docx_path', 'Descargar Word'), ('md_path', 'Descargar Markdown')):
        path = Path(record[column]) if record[column] else None
        if path and path.is_file():
            st.download_button(label, path.read_bytes(), file_name=path.name)
    st.subheader('Evaluaciones anteriores')
    board = []
    for record in history:
        output = json.loads(record['json'])['output']
        board.append({'Idea': record['idea'], 'Fecha': record['created_at'],
                      **{QUESTIONS[k]: output['questions'][k]['verdict_class'] for k in QUESTION_KEYS},
                      'Veredicto': output['verdict_class']})
    st.dataframe(colored(pd.DataFrame(board), [*QUESTIONS.values(), 'Veredicto']), hide_index=True, width='stretch')
