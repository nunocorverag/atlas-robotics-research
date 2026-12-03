"""Keep-or-discard controls shown under a finished result."""
import streamlit as st

from atlas.i18n import t
from atlas.sharing import can_decide, discard, keep
from atlas.ui.cloud import RUNTIME


def decision(db, job, where=''):
    if not job:
        return
    if job.get('shared'):
        st.caption(t('Guardado en el archivo compartido: cualquiera que abra Atlas lo puede ver.'))
        return
    if job['status'] != 'done':
        return
    local = (RUNTIME.get() or {}).get('budget') is None
    if not can_decide(job, st.session_state.get('atlas_owner'), local):
        st.caption(t('Sin guardar: desaparece cuando la aplicación se reinicia.'))
        return
    with st.container(border=True):
        st.write(t('¿Guardar este resultado? Si lo guardas, queda en el archivo compartido y cualquiera que abra Atlas lo puede ver. Si no decides, desaparece cuando la aplicación se reinicia.'))
        keep_col, discard_col = st.columns(2)
        if keep_col.button(t('Guardar en el archivo compartido'), key=f'keep_{where}_{job["id"]}', type='primary'):
            keep(db, job['id'])
            st.rerun()
        if discard_col.button(t('Descartar'), key=f'discard_{where}_{job["id"]}'):
            discard(db, job['id'])
            for key in ('selected_job', 'selected_evaluation', '_open_job'):
                st.session_state.pop(key, None)  # the picked item no longer exists
            st.rerun()
