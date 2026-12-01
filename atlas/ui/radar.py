"""Cohort overview and human layer review."""
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import streamlit as st

from atlas.ui.cloud import backend_select, ready

from atlas.interface import heading
from atlas.radar import entries, refresh_links, correct_layer, robot_share, LAYERS, LABELS, COLORS
from atlas.store import rows


def show_radar(db, launch):
    heading('Radar', 'Qué vende cada empresa y dónde se acumulan las propuestas.', 'Cohortes')
    refresh_links(db)
    items = entries(db)
    numerator, denominator = robot_share(items)
    if denominator:
        st.markdown(f'**{numerator / denominator:.1%}** vende un robot completo: {numerator} de {denominator} entradas '
                    'clasificadas de robótica. Se excluyen no robótica y sin clasificar.')
    else:
        st.info('Sin denominador: no hay entradas clasificadas de robótica.')
    cohorts = rows(db, 'SELECT * FROM cohorts ORDER BY id')
    if not cohorts:
        st.info('Importa una cohorte con atlas radar-import. No hay listas cargadas.')
        return
    chart = []
    for cohort in cohorts:
        for layer in LAYERS:
            chart.append({'Cohorte': cohort['name'] + ' (' + cohort['key'] + ')', 'Capa': LABELS[layer],
                          'Entradas': sum(e['cohort_id'] == cohort['id'] and e['layer'] == layer for e in items)})
    fig = px.bar(pd.DataFrame(chart), y='Cohorte', x='Entradas', color='Capa', orientation='h',
                 text='Entradas', color_discrete_map={LABELS[k]: v for k, v in COLORS.items()},
                 category_orders={'Capa': list(LABELS.values())})
    fig.update_layout(barmode='stack')
    st.plotly_chart(fig, width='stretch')
    cohort_key = st.selectbox('Cohorte', ['Todas'] + [c['key'] for c in cohorts])
    layer = st.selectbox('Capa', ['Todas'] + list(LAYERS), format_func=lambda x: LABELS.get(x, x))
    search = st.text_input('Buscar empresa o descripción')
    filtered = [e for e in items if (cohort_key == 'Todas' or e['cohort_key'] == cohort_key)
                and (layer == 'Todas' or e['layer'] == layer)
                and search.casefold() in (e['name'] + ' ' + (e['tagline'] or '')).casefold()]
    st.caption('Las descripciones son texto de la lista publicada. Las capas de origen modelo son interpretaciones automáticas.')
    frame = pd.DataFrame([{'Cohorte': e['cohort'], 'Capa': LABELS[e['layer']], 'Nombre': e['name'],
                           'Descripción': e['tagline'], 'Origen': {'lista': 'Lista', 'modelo': 'Modelo', 'revision': 'Revisión'}[e['layer_origin']], 'Razón': e['layer_reason'],
                           'Fuente': e['source_url'], 'Empresa': '?atlas_page=Empresa&atlas_company=' +
                           quote(next(
                               (r['name'] for r in rows(db, 'SELECT name FROM entities WHERE id=?', (e['entity_id'],))), e['name']))
                           if e['entity_id'] else None} for e in filtered])
    st.dataframe(frame, hide_index=True, width='stretch', column_config={
        'Empresa': st.column_config.LinkColumn('Empresa', display_text='Abrir empresa'),
        'Fuente': st.column_config.LinkColumn('Fuente')})
    if not filtered:
        return
    ids = [e['id'] for e in filtered]
    labels = {e['id']: e['name'] + ' · ' + e['cohort_key'] for e in filtered}
    available = [e['id'] for e in filtered if e['status'] != 'investigando']
    selected = st.multiselect('Entradas para investigar', available, format_func=labels.get)
    backend = backend_select('Investigador del radar', ['claude', 'codex', 'agy'], web=True)
    if st.button('Investigar entradas seleccionadas', disabled=not selected or not ready(backend, web=True, show_message=False)):
        launch(selected, backend)
    chosen = st.selectbox('Corregir capa de', ids, format_func=labels.get)
    current = next(e for e in filtered if e['id'] == chosen)
    revised = st.selectbox('Capa corregida', LAYERS, index=LAYERS.index(current['layer']),
                           format_func=LABELS.get, key=f'radar_layer_{chosen}')
    reason = st.text_input('Razón de la corrección', value=current['layer_reason'] or '', key=f'radar_reason_{chosen}')
    if st.button('Guardar revisión'):
        correct_layer(db, chosen, revised, reason)
        st.rerun()
    jobs = rows(db, '''SELECT DISTINCT j.id,j.status,j.prompt FROM jobs j JOIN radar_entry_jobs r ON r.job_id=j.id
        ORDER BY j.started DESC LIMIT 10''')
    if jobs:
        st.dataframe(pd.DataFrame(jobs).rename(columns={'id': 'Trabajo', 'status': 'Estado', 'prompt': 'Pedido'}), hide_index=True)
    if st.button('Actualizar radar'):
        st.rerun()
