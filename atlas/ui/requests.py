"""Request list, chat, leads and editable advisor reply."""
from pathlib import Path

import pandas as pd
import streamlit as st
from atlas.i18n import localized_format, t, tr_data

from atlas.ui.cloud import backend_select, ready

from atlas.interface import heading
from atlas.requests import STATUSES, draft_reply, list_requests, request_messages, set_status
from atlas.store import now, rows

LABELS = {'pending': 'Pendiente', 'in_progress': 'En curso', 'answered': 'Respondido', 'discarded': 'Descartado'}


def show_requests(db, launch):
    heading(t('Encargos'), t('Los pedidos del profe, su evidencia y la próxima respuesta.'), t('Bandeja del asesor'))
    left, right = st.columns([1, 2.2], gap='large')
    with left:
        status = st.selectbox(t('Filtrar por estado'), ['Todos'] + list(STATUSES), format_func=localized_format(lambda x: LABELS.get(x, x)))
        requests = list_requests(db, None if status == 'Todos' else status)
        if not requests:
            st.info(t('No hay encargos con este estado. Importa un chat con ingest-chat.'))
            return
        ids = [r['id'] for r in requests]
        if st.session_state.get('selected_request') not in ids:
            st.session_state['selected_request'] = ids[0]
        for request in requests:
            with st.container(border=True):
                st.caption(t(request['opened_ts'][:10] + ' · ' + LABELS[request['status']]))
                st.badge(t(LABELS[request['status']]))
                if st.button(t(request['title']), key='request_' + str(request['id']), width='stretch'):
                    st.session_state['selected_request'] = request['id']
                    st.rerun()
                st.caption(t(f'{t(request['n_leads'])} leads'))
    rid = st.session_state['selected_request']
    st.query_params['atlas_request'] = str(rid)
    request = next(r for r in requests if r['id'] == rid)
    with right:
        st.subheader(t(request['title']))
        status_key = 'request_status_' + str(rid)
        def status_changed():
            st.session_state[status_key + '_changed'] = True
        if not st.session_state.get(status_key + '_changed'):
            st.session_state[status_key] = request['status']
        st.selectbox(t('Estado del encargo'), STATUSES, index=STATUSES.index(request['status']),
                     format_func=localized_format(LABELS.get), key=status_key, on_change=status_changed)
        if st.session_state.pop(status_key + '_changed', False):
            set_status(db, rid, st.session_state[status_key])
            st.rerun()
        for message in request_messages(db, rid):
            with st.chat_message('assistant' if message['from_advisor'] else 'user'):
                st.caption(t(message['sender'] + ' · ' + message['ts'].replace('T', ' ')))
                st.text(t(message['body']))
                path = Path(message['media_path']) if message['media_path'] else None
                if path and path.is_file() and message['media_kind'] == 'imagen':
                    st.image(str(path), width=320)
                elif path and message['media_kind'] == 'documento':
                    st.caption(t(t('Documento: ') + path.name))
        st.markdown(t('#### Leads'))
        leads = rows(db, 'SELECT * FROM leads WHERE request_id=? ORDER BY id', (rid,))
        selected = []
        if leads:
            frame = pd.DataFrame([{'Seleccionar': False, 'Nombre': l['name'], 'Descripción': tr_data(l['tagline']) or '',
                                   'Estado': t(l['status'])} for l in leads])
            edited = st.data_editor(frame, hide_index=True, disabled=['Nombre', 'Descripción', 'Estado'],
                                    key='request_leads_' + str(rid), width='stretch',
                                    column_config={c: t(c) for c in frame.columns})
            selected = [l['id'] for l, checked in zip(leads, edited['Seleccionar']) if checked and l['status'] == 'new']
        else:
            st.caption(t('No hay leads nuevas extraídas de imágenes.'))
        backend = backend_select(t('Investigador de leads'), ['claude', 'codex', 'agy'], web=True, key='lead_backend')
        if st.button(t('Investigar seleccionadas'), disabled=not selected or not ready(backend, web=True, show_message=False)):
            launch(rid, selected, backend)
        if st.button(t('Actualizar encargo')):
            st.rerun()
        linked = rows(db, '''SELECT e.id,e.name FROM entities e JOIN request_entities re ON re.entity_id=e.id
            WHERE re.request_id=? ORDER BY e.name''', (rid,))
        if linked:
            st.markdown(t('#### En la base'))
            for entity in linked:
                if st.button(t(entity['name'] + ' →'), key=f"request_entity_{rid}_{entity['id']}", type='tertiary'):
                    st.session_state['_open_company'] = entity['name']
                    st.rerun()
        st.markdown(t('#### Respuesta para el profe'))
        writer = backend_select(t('Redactor de respuesta'), ['claude', 'ollama'])
        draft_key = 'reply_draft_' + str(rid)
        if st.button(t('Redactar respuesta'), disabled=not ready(writer, show_message=False)) and ready(writer):
            try:
                with st.spinner(t('Redactando con la evidencia del encargo')):
                    st.session_state[draft_key] = draft_reply(db, rid, writer)
            except Exception as exc:
                st.error(t(f'{t('No se pudo redactar: ')}{t(exc)}'))
        if draft_key not in st.session_state:
            st.session_state[draft_key] = request['reply_draft'] or ''
        text = st.text_area(t('Borrador editable'), key=draft_key, height=180)
        if text != (request['reply_draft'] or ''):
            db.execute('UPDATE requests SET reply_draft=?,updated_at=? WHERE id=?', (text, now(), rid))
            db.commit()
        st.caption(t('El borrador se guarda al editarlo. Revísalo antes de enviarlo por chat.'))
