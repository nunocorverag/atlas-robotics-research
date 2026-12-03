"""Local presentation primitives for the Atlas reading workspace."""
from datetime import datetime
from html import escape
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import streamlit as st
from atlas.i18n import t, language


def apply_style():
    css = (Path(__file__).with_name('interface.css')).read_text()
    st.markdown(t(f'<style>{t(css)}</style>'), unsafe_allow_html=True)


def eyebrow(text):
    st.markdown(t(f'<div class="eyebrow">{t(escape(text))}</div>'), unsafe_allow_html=True)


def heading(title, description=None, section=None):
    if section:
        eyebrow(t(section))
    st.title(t(title))
    if description:
        st.markdown(t(f'<p class="page-deck">{t(escape(t(description)))}</p>'), unsafe_allow_html=True)


def masthead(page, count, segments):
    st.markdown(
        t(f'<div class="masthead"><span>ATLAS / {t(escape(t(page).upper()))}</span><span>{t(count)}{t(' empresas <i>·</i> ')}{t(segments)} {t('segmentos')}</span></div>'),
        unsafe_allow_html=True)


def date_label(value):
    if not value:
        return t('Sin fecha')
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo('America/Mexico_City')).strftime('%d.%m.%Y · %H:%M')
    except ValueError:
        return str(value)


JOB_STATUS = {'done': 'Completado', 'running': 'En curso', 'failed': 'No completado'}


def job_stamp(job):
    status = job['status']
    kind = {'research': 'Investigación', 'analysis': 'Informe', 'evaluation': 'Evaluación de idea'}.get(job['kind'], 'Consulta')
    st.markdown(
        t(f'<div class="job-stamp"><span class="status {t(escape(status))}">{t(escape(JOB_STATUS.get(status, status)))}</span><span>{t(kind)}</span><span>{t(escape(date_label(job['started'])))}</span></div>'),
        unsafe_allow_html=True)


def coverage(items):
    """Small, accessible counts instead of repeated full-width KPI cards."""
    content = ''.join(f'<div><strong>{escape(str(value))}</strong><span>{escape(t(label))}</span></div>'
                      for label, value in items)
    st.markdown(t(f'<div class="coverage">{t(content)}</div>'), unsafe_allow_html=True)


FIELD_LABELS = {
    'founded_year': 'Fundación', 'end_year': 'Cierre', 'capital_raised_musd': 'Capital recaudado',
    'last_valuation_musd': 'Última valuación', 'acquisition_price_musd': 'Precio de adquisición',
    'revenue_musd': 'Ingresos', 'net_income_musd': 'Resultado neto', 'gross_margin_pct': 'Margen bruto',
    'unit_price_usd': 'Precio', 'units_sold': 'Unidades vendidas', 'units_deployed': 'Unidades desplegadas',
    'employees': 'Personal', 'years_to_first_paying_customer': 'Años hasta el primer cliente',
    'market_size_musd': 'Tamaño de mercado', 'market_cagr_pct': 'Crecimiento anual del mercado',
    'model_accuracy_pct': 'Exactitud del modelo', 'accuracy_pct': 'Exactitud', 'precision_pct': 'Precisión',
    'time_to_model_weeks': 'Tiempo hasta el modelo', 'initial_validation_time_weeks': 'Validación inicial',
    'time_to_model_reduction_pct': 'Reducción del tiempo hasta el modelo',
    'active_projects_by_plan': 'Proyectos por plan', 'deployment_capability': 'Opciones de despliegue',
    'platform_scope': 'Alcance de la plataforma', 'model_lifecycle_capability': 'Ciclo de vida del modelo',
    'use_cases': 'Aplicaciones', 'clients': 'Clientes', 'labeling_speedup_x': 'Velocidad de etiquetado',
    'robotic_data_capture_capability': 'Captura de datos', 'service_uptime_commitment_pct': 'Disponibilidad comprometida',
    'ipo_raise_musd': 'Capital obtenido en la salida a bolsa', 'net_loss_mkrw': 'Pérdida neta',
    'cumulative_net_loss_mkrw': 'Pérdida neta acumulada', 'humanoid_revenue_share_pct': 'Porcentaje de ingresos por humanoides',
    'humanoid_customer_research_share_pct': 'Porcentaje de clientes de investigación en humanoides',
    'h_index': 'Índice h', 'citations': 'Citas académicas', 'papers': 'Publicaciones',
    'companies_founded': 'Empresas fundadas', 'capital_raised_by_companies_musd': 'Capital de sus empresas',
    'gov_funding_musd': 'Financiamiento público',
    'net_loss': 'Pérdida neta', 'net_income': 'Utilidad neta',
    'revenue': 'Ingresos', 'capital_raised': 'Capital recaudado',
    'last_valuation': 'Última valuación', 'unit_price': 'Precio por unidad',
    'citation_count': 'Citas académicas', 'portfolio_companies': 'Empresas en la cartera',
    'jpl_tenure_years': 'Años en el JPL', 'prize_eur': 'Premio',
    'role_nasa': 'Cargo en la NASA', 'role_texas_am': 'Cargo en Texas A&M',
    'years_investment_experience': 'Años de experiencia en inversión',
}


UNIT_LABELS = {
    'MUSD': 'millones de dólares', 'MCNY': 'millones de yuanes', 'MKRW': 'millones de wones',
    'MEUR': 'millones de euros', 'MHKD': 'millones de dólares de Hong Kong',
    'MCHF': 'millones de francos suizos', 'MXN': 'pesos mexicanos', 'USD': 'dólares',
    'CNY': 'yuanes', 'EUR': 'euros', 'KRW': 'wones', 'pct': '%', '%': '%',
    'percent': '%', 'year': 'año', 'years': 'años', 'weeks': 'semanas',
    'projects': 'proyectos', 'clients': 'clientes', 'capability': '',
    'citations': 'citas', 'index': '', 'years': 'años', 'companies': 'empresas',
    'BRL': 'reales brasileños', 'USD_per_12_month_deployment': 'dólares por despliegue de 12 meses',
    'year': 'año', 'start_year': 'año de inicio', 'days': 'días',
    'machines': 'máquinas', 'peaches/minute': 'duraznos por minuto',
    'peaches_per_minute': 'duraznos por minuto', 'use_cases': '', 'x': 'veces',
}


WORDS = {
    'net': 'neta', 'loss': 'pérdida', 'income': 'utilidad', 'revenue': 'ingresos',
    'share': 'porcentaje', 'humanoid': 'humanoides', 'ipo': 'salida a bolsa',
    'raise': 'capital obtenido', 'capital': 'capital', 'raised': 'recaudado',
    'price': 'precio', 'unit': 'unidad', 'customer': 'cliente', 'customers': 'clientes',
    'research': 'investigación', 'funding': 'financiamiento', 'gov': 'público',
    'units': 'unidades', 'sold': 'vendidas', 'founded': 'fundadas', 'company': 'empresa',
    'companies': 'empresas', 'valuation': 'valuación', 'last': 'última',
    'market': 'mercado', 'size': 'tamaño', 'growth': 'crecimiento',
    'operational': 'operativos', 'countries': 'países', 'employees': 'empleados',
    'factor': 'factor', 'count': 'cantidad', 'days': 'días', 'time': 'tiempo',
    'reduction': 'reducción', 'assets': 'activos', 'inspected': 'inspeccionados',
    'citations': 'citas académicas', 'papers': 'publicaciones', 'index': 'índice',
}


def unit_label(unit):
    return t(UNIT_LABELS.get(unit, str(unit or '').replace('_', ' ')))


def field_label(field):
    if field in FIELD_LABELS:
        return t(FIELD_LABELS[field])
    clean = re.sub(r'_(?:musd|mcny|mkrw|meur|mhkd|mchf|mxn|usd|cny|eur|krw|pct)(?=_|$)', '', field or '')
    clean = re.sub(r'_\d{4}$', '', clean)
    if clean in FIELD_LABELS:
        return t(FIELD_LABELS[clean])
    return (' '.join(clean.split('_')) if language() == 'en' else
            ' '.join(WORDS.get(word, word) for word in clean.split('_'))).capitalize()
