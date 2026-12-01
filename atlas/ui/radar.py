"""Cohort overview and human layer review."""
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import streamlit as st
from atlas.i18n import localized_format, t, tr_data, display_frame, display_figure

from atlas.ui.cloud import backend_select, ready

from atlas.interface import heading
from atlas.radar import entries, refresh_links, correct_layer, robot_share, LAYERS, LABELS, COLORS
from atlas.store import rows


def show_radar(db, launch):
    heading(t('Radar'), t('Qué vende cada empresa y dónde se acumulan las propuestas.'), t('Cohortes'))
    refresh_links(db)
    items = entries(db)
    numerator, denominator = robot_share(items)
    if denominator:
        st.markdown(t(f'**{t(numerator / denominator):.1%}{t('** vende un robot completo: ')}{t(numerator)}{t(' de ')}{t(denominator)}{t(' entradas clasificadas de robótica. Se excluyen no robótica y sin clasificar.')}'))
    else:
        st.info(t('Sin denominador: no hay entradas clasificadas de robótica.'))
    cohorts = rows(db, 'SELECT * FROM cohorts ORDER BY id')
    if not cohorts:
        st.info(t('Importa una cohorte con atlas radar-import. No hay listas cargadas.'))
        return
    chart = []
    for cohort in cohorts:
        for layer in LAYERS:
            chart.append({'Cohorte': tr_data(cohort['name']) + ' (' + cohort['key'] + ')', 'Capa': LABELS[layer],
                          'Entradas': sum(e['cohort_id'] == cohort['id'] and e['layer'] == layer for e in items)})
    fig = px.bar(pd.DataFrame(chart), y='Cohorte', x='Entradas', color='Capa', orientation='h',
                 text='Entradas', color_discrete_map={LABELS[k]: v for k, v in COLORS.items()},
                 category_orders={'Capa': list(LABELS.values())})
    fig.update_layout(barmode='stack')
    st.plotly_chart(display_figure(fig), width='stretch')
    cohort_key = st.selectbox(t('Cohorte'), ['Todas'] + [c['key'] for c in cohorts], format_func=localized_format())
    layer = st.selectbox(t('Capa'), ['Todas'] + list(LAYERS), format_func=localized_format(lambda x: LABELS.get(x, x)))
    search = st.text_input(t('Buscar empresa o descripción'))
    filtered = [e for e in items if (cohort_key == 'Todas' or e['cohort_key'] == cohort_key)
                and (layer == 'Todas' or e['layer'] == layer)
                and search.casefold() in (e['name'] + ' ' + (e['tagline'] or '')).casefold()]
    st.caption(t('Las descripciones son texto de la lista publicada. Las capas de origen modelo son interpretaciones automáticas.'))
    frame = pd.DataFrame([{'Cohorte': e['cohort'], 'Capa': LABELS[e['layer']], 'Nombre': e['name'],
                           'Descripción': e['tagline'], 'Origen': {'lista': 'Lista', 'modelo': 'Modelo', 'revision': 'Revisión'}[e['layer_origin']], 'Razón': e['layer_reason'],
                           'Fuente': e['source_url'], 'Empresa': '?atlas_page=Empresa&atlas_company=' +
                           quote(next(
                               (r['name'] for r in rows(db, 'SELECT name FROM entities WHERE id=?', (e['entity_id'],))), e['name']))
                           if e['entity_id'] else None} for e in filtered])
    st.dataframe(display_frame(frame), hide_index=True, width='stretch', column_config={
        t('Empresa'): st.column_config.LinkColumn(t('Empresa'), display_text=t('Abrir empresa')),
        t('Fuente'): st.column_config.LinkColumn(t('Fuente'))})
    if not filtered:
        return
    ids = [e['id'] for e in filtered]
    labels = {e['id']: e['name'] + ' · ' + e['cohort_key'] for e in filtered}
    available = [e['id'] for e in filtered if e['status'] != 'investigando']
    selected = st.multiselect(t('Entradas para investigar'), available, format_func=localized_format(labels.get))
    backend = backend_select(t('Investigador del radar'), ['claude', 'codex', 'agy'], web=True)
    if st.button(t('Investigar entradas seleccionadas'), disabled=not selected or not ready(backend, web=True, show_message=False)):
        launch(selected, backend)
    chosen = st.selectbox(t('Corregir capa de'), ids, format_func=localized_format(labels.get))
    current = next(e for e in filtered if e['id'] == chosen)
    revised = st.selectbox(t('Capa corregida'), LAYERS, index=LAYERS.index(current['layer']),
                           format_func=localized_format(LABELS.get), key=f'radar_layer_{chosen}')
    reason = st.text_input(t('Razón de la corrección'), value=tr_data(current['layer_reason']) or '', key=f'radar_reason_{chosen}')
    if st.button(t('Guardar revisión')):
        correct_layer(db, chosen, revised, reason)
        st.rerun()
    jobs = rows(db, '''SELECT DISTINCT j.id,j.status,j.prompt FROM jobs j JOIN radar_entry_jobs r ON r.job_id=j.id
        ORDER BY j.started DESC LIMIT 10''')
    if jobs:
        st.dataframe(display_frame(pd.DataFrame(jobs).rename(columns={'id': 'Trabajo', 'status': 'Estado', 'prompt': 'Pedido'})), hide_index=True)
    if st.button(t('Actualizar radar')):
        st.rerun()
