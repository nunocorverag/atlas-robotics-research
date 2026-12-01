"""Runtime availability and private cloud model configuration for the UI."""
import os
import shutil
from urllib.request import urlopen

import streamlit as st
from atlas.i18n import localized_format, t

from atlas.models import MODEL_UNAVAILABLE, RUNTIME
from atlas.access import AccessBudget, access_codes, daily_cap


@st.cache_data(ttl=60, show_spinner=False)
def local_backends():
    available = [name for name in ('claude', 'codex', 'agy') if shutil.which(name)]
    try:
        with urlopen('http://127.0.0.1:11434/api/tags', timeout=1) as response:
            if response.status == 200:
                available.append('ollama')
    except (OSError, TimeoutError):
        pass
    return available


def configure():
    try:
        secrets = dict(st.secrets)
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        secrets = {}
    key = os.environ.get('GEMINI_API_KEY') or secrets.get('GEMINI_API_KEY')
    local = local_backends()
    budget = None
    if not local:
        code = st.sidebar.text_input(t('Código de acceso'), type='password')
        budget = AccessBudget(code, access_codes(secrets), daily_cap(secrets))
        if budget.name is not None:
            st.sidebar.write(t(f'{t('Hola, ')}{t(budget.name)}{t(': te quedan ')}{t(budget.remaining)}{t(' consultas')}'))
        reason = budget.reason()
        if reason:
            st.sidebar.info(t(reason))
    runtime = {'key': key, 'budget': budget,
               'default': 'ollama' if 'ollama' in local else ('gemini' if key or not local else local[0])}
    RUNTIME.set(runtime)
    return runtime


def backend_select(label, choices, *, web=False, container=None, **kwargs):
    available = [name for name in choices if name in local_backends()]
    if not web and 'gemini' not in available and (RUNTIME.get() or {}).get('key'):
        available.append('gemini')
    if not available:
        st.info(t(t('La investigación web requiere herramientas locales (claude, codex o agy).') if web else MODEL_UNAVAILABLE))
    return (container or st).selectbox(t(label), available, **kwargs, format_func=localized_format())


def ready(backend=None, *, web=False, show_message=True):
    runtime = RUNTIME.get() or {}
    budget = runtime.get('budget')
    reason = budget.reason() if budget is not None else None
    if not reason and web and backend not in local_backends():
        reason = 'La investigación web requiere herramientas locales (claude, codex o agy).'
    if not reason and not web and (backend == 'gemini' or backend is None and runtime.get('default') == 'gemini') and not runtime.get('key'):
        reason = MODEL_UNAVAILABLE
    if reason and show_message:
        st.info(t(reason))
    return reason is None
