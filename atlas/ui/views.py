"""Landing page and people profiles, backed by visible evidence only."""
import json
import re
from html import escape
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
from atlas.i18n import localized_format, t, tr_data, display_figure, language

from atlas.ui.cloud import ready

from atlas.export import LABELS
from atlas.interface import coverage, eyebrow, field_label, heading, unit_label
from atlas.store import ROOT, VISIBLE, rows

FOUNDER_TYPES = {'founded', 'cofounded', 'leads'}
RELATION_LABELS = {
    'founded': 'Fundó', 'cofounded': 'Cofundó', 'leads': 'Dirige',
    'professor_at': 'Enseña en', 'researches_at': 'Investiga en', 'invests_in': 'Invierte en',
    'board_member_of': 'Consejo de', 'advises': 'Asesora', 'moderates': 'Modera',
    'panelist_at': 'Panelista en', 'alumnus_of': 'Estudió en', 'worked_at': 'Trabajó en',
}


@st.cache_data(show_spinner=False)
def _cached_rows(_db, path, mtime, sql, args):
    return rows(_db, sql, args)


def ui_rows(db, sql, args=()):
    path = Path(db.execute('PRAGMA database_list').fetchone()['file'])
    wal = Path(str(path) + '-wal')
    mtime = (path.stat().st_mtime_ns if path.exists() else 0,
             wal.stat().st_mtime_ns if wal.exists() else 0)
    return _cached_rows(db, str(path), mtime, sql, tuple(args))


def display_relation(value):
    return t(RELATION_LABELS.get(value, (value or '').replace('_', ' ').capitalize()))


def visible_relations(db, entity_id):
    return ui_rows(db, f'''SELECT r.type, r.source_entity, r.target_entity, e.id AS other_id,
            e.name, e.kind, e.segment, e.outcome
        FROM relations r JOIN entities e ON e.id = CASE WHEN r.source_entity=? THEN r.target_entity ELSE r.source_entity END
        WHERE (r.source_entity=? OR r.target_entity=?)
          AND (r.fact_id IS NULL OR r.fact_id IN (SELECT id FROM facts WHERE {VISIBLE}))
        ORDER BY e.name''', (entity_id, entity_id, entity_id))


def initials(name):
    words = (name or '').split()
    return ''.join(x[0] for x in (words[:1] + words[-1:] if len(words) > 1 else words)).upper()


def fact_value(f):
    unit_code = str(f.get('unit') or '')
    try:
        number = float(f['value'])
        if re.fullmatch(r'M[A-Z]{3}', unit_code) and unit_code != 'MXN' and abs(number) >= 1000:
            # Display large amounts in billions rather than thousands of millions.
            billions = number / 1000
            text = f'{billions:,.0f}' if billions.is_integer() else f'{billions:,.1f}'
            label = unit_label(unit_code)
            if language() == 'en':
                return f'{text} billion {label.replace("million ", "", 1)}'
            return f'{text} {t("mil")} {label}'
        if str(f.get('field') or '').endswith('_year') and number.is_integer():
            return f'{number:.0f}'  # a year is not a quantity: no thousands separator
        value = f'{number:,.0f}' if number.is_integer() else f'{number:,.2f}'.rstrip('0').rstrip('.')
    except (TypeError, ValueError):
        value = tr_data(str(f['value']))
    unit = unit_label(f.get('unit'))
    return value + ('%' if unit == '%' else f' {unit}' if unit else '')


def fact_summary(f):
    return f"{field_label(f['field'])}: {fact_value(f)}"


def finding_supported(body, facts):
    """Publish a numeric finding only when all figures have visible evidence nearby."""
    if not facts:
        return False
    values = set()
    years = set()
    for fact in facts:
        try:
            values.add(float(str(fact['value']).replace(',', '')))
        except (TypeError, ValueError):
            pass
        if fact.get('as_of'):
            years.update(int(year) for year in re.findall(r'20\d{2}', fact['as_of']))
    tokens = re.findall(r'(?<![\w])\d[\d,.]*(?![\w])', body)
    for token in tokens:
        number = float(token.replace(',', ''))
        if number not in values and number * 1000 not in values and number not in years:
            return False
    return True


def person_events(db, people):
    ids = {p['id'] for p in people}
    return sorted({r['name'] for p in people for r in visible_relations(db, p['id'])
                   if r['kind'] == 'event' and r['other_id'] not in ids},
                  key=lambda name: ('IROS' not in name.upper(), name))


def person_card(person, key):
    st.markdown(t(f'<div class="person-card"><div class="avatar">{t(escape(initials(person['name'])))}</div><div><div class="person-name">{t(escape(person['name']))}</div><p>{t(escape(tr_data(person.get('role')) or t('Cargo por documentar')))}</p><small>{t(escape(tr_data(person.get('affiliation')) or t('Afiliación por documentar')))}</small></div></div>'),
                unsafe_allow_html=True)
    if st.button(t('Ver perfil'), key=key, width='stretch'):
        st.session_state['_open_person'] = person['name']
        st.rerun()


def show_home(db, entities, segments, visible_count, show_result, show_fact, ask, open_job):
    heading(t('Quién paga y quién espera'),
            t('Empresas, personas y evidencia para entender quién convierte la robótica en negocio.'),
            t('Observatorio de robótica'))
    companies = [e for e in entities if e.get('kind') == 'company' and e.get('segment')]
    people = ui_rows(db, "SELECT * FROM entities WHERE kind='person' ORDER BY name")
    jobs = ui_rows(db, "SELECT * FROM jobs WHERE kind='research' ORDER BY started DESC LIMIT 3")
    coverage([(t('empresas'), len(companies)), (t('personas'), len(people)), (t('cifras verificadas'), visible_count), (t('segmentos'), len(segments)), (t('investigaciones'), db.execute("SELECT COUNT(*) FROM jobs WHERE kind='research'").fetchone()[0])])
    st.divider()
    findings = json.loads((ROOT / 'data/findings.json').read_text())
    for i, finding in enumerate(findings):
        related = [e for e in companies if e['name'] in finding.get('entities', [])]
        visible = ui_rows(db, f'''SELECT f.* FROM facts f JOIN entities e ON e.id=f.entity_id
            WHERE e.name IN ({','.join('?' for _ in related)}) AND f.{VISIBLE.replace(' review', ' f.review')}
            ORDER BY f.id''', tuple(e['name'] for e in related)) if related else []
        with st.container(border=True):
            st.markdown(t(f'<div class="finding-no">{t(i + 1):02d} / {t(escape(LABELS.get(finding['segment'], finding['segment'])))}</div>'), unsafe_allow_html=True)
            st.markdown(t(f'### {t(tr_data(finding['title']))}'))
            if finding_supported(tr_data(finding['body']), visible):
                st.write(t(tr_data(finding['body'])))
                st.caption(t('Conclusión de las notas de investigación. Abajo, las cifras y fuentes que la sostienen.'))
                with st.expander(t(f'{t('Fuentes verificadas relacionadas (')}{t(len(visible))})')):
                    for f in visible:
                        show_fact(f)
            else:
                st.caption(t('La lectura espera evidencia verificada para mostrar todas sus cifras.'))
            cols = st.columns(min(len(related), 3) + 1)
            for j, e in enumerate(related[:3]):
                if cols[j].button(t(e['name'] + ' →'), key=f'finding_company_{i}_{j}', type='tertiary'):
                    st.session_state['_open_company'] = e['name']
                    st.rerun()
            if cols[-1].button(t('Ver segmento →'), key=f'finding_segment_{i}', type='tertiary'):
                st.session_state['panorama_segment'] = finding['segment']
                st.session_state['_open_view'] = 'Overview'
                st.rerun()
    st.divider()
    eyebrow(t('Pregunta al archivo'))
    with st.form('home_ask'):
        prompt = st.text_input(t('Una pregunta, con respuesta y citas'), placeholder=t('¿Qué empresa tiene ingresos verificables?'))
        submitted = st.form_submit_button(t('Preguntar al Atlas'), disabled=not ready(show_message=False), type='primary')
    if submitted and prompt.strip() and ready():
        try:
            with st.spinner(t('Buscando en la evidencia')):
                st.session_state['home_result'] = ask(db, prompt)
        except Exception as exc:
            st.error(t(f'{t('No se pudo responder: ')}{t(exc)}'))
    if st.session_state.get('home_result'):
        show_result(db, st.session_state['home_result'])
    st.divider()
    eyebrow(t('Explorar por segmento'))
    for pair in [segments[i:i + 2] for i in range(0, len(segments), 2)]:
        cols = st.columns(2)
        for col, segment in zip(cols, pair):
            members = [e for e in companies if e['segment'] == segment]
            figures = ui_rows(db, f'''SELECT f.value FROM facts f LEFT JOIN entities e ON e.id=f.entity_id
                WHERE COALESCE(e.segment,f.segment)=? AND f.{VISIBLE.replace(' review', ' f.review')}''', (segment,))
            count = 0
            for figure in figures:
                try:
                    float(figure['value'])
                    count += 1
                except (TypeError, ValueError):
                    pass
            summary = db.execute("SELECT summary FROM segment_summaries WHERE segment=? AND origin='synthesis'", (segment,)).fetchone()
            passed = db.execute("SELECT COUNT(*) FROM entities e JOIN grid g ON g.entity_id=e.id WHERE e.segment=? AND g.review!='rejected' AND g.verdict_class='pass'", (segment,)).fetchone()[0]
            with col, st.container(border=True):
                st.markdown(t(f'#### {t(LABELS.get(segment, segment))}'))
                st.caption(t(f'{t(len(members))}{t(' empresas · ')}{t(count)}{t(' cifras verificadas · ')}{t(passed)}{t(' pasan la rejilla')}'))
                if summary:
                    excerpt = re.sub(r'\[f\d+\]', '', summary['summary']).strip().split('\n')[0]
                    st.write(t(excerpt[:145] + ('...' if len(excerpt) > 145 else '')))
                else:
                    st.caption(t('Síntesis pendiente. Abre el segmento para revisar sus fuentes.'))
                if st.button(t('Abrir panorama →'), key='tile_' + segment, type='tertiary'):
                    st.session_state['panorama_segment'] = segment
                    st.session_state['_open_view'] = 'Overview'
                    st.rerun()
    st.divider()
    eyebrow(t('Investigaciones recientes'))
    if jobs:
        for job in jobs:
            if st.button(t(job['prompt']), key='home_job_' + job['id'], type='tertiary'):
                open_job(job['id'])
            st.caption(t(t('Completada') if job['status'] == 'done' else t('En curso') if job['status'] == 'running' else t('No completada')))
    else:
        st.info(t('Todavía no hay investigaciones guardadas.'))
    st.divider()
    eyebrow(t('Personas detrás de las empresas'))
    if people:
        for person in people[:4]:
            person_card(person, 'home_person_' + str(person['id']))
    else:
        st.info(t('Los perfiles aparecerán cuando se incorporen los participantes de la investigación.'))
    if st.button(t('Explorar personas →'), key='go_people'):
        st.session_state['_open_view'] = 'People'
        st.rerun()


def ego_figure(person, relations):
    count = len(relations)
    fig = go.Figure()
    import math
    for i, rel in enumerate(relations):
        angle = 2 * math.pi * i / max(count, 1) - math.pi / 2
        x, y = math.cos(angle), math.sin(angle)
        fig.add_trace(go.Scatter(x=[0, x], y=[0, y], mode='lines', line=dict(color='#c7cabb', width=1),
                                 hoverinfo='skip', showlegend=False))
        fig.add_annotation(x=x * .53, y=y * .53, text=display_relation(rel['type']), showarrow=False,
                           font=dict(size=10, color='#686e62'), bgcolor='#f6f4ee')
        color = '#a0442d' if rel['kind'] == 'company' else '#607a7d' if rel['kind'] == 'event' else '#85916b'
        fig.add_trace(go.Scatter(x=[x], y=[y], mode='markers+text', marker=dict(size=18, color=color),
                                 text=[rel['name']], textposition='bottom center', name=rel['name'],
                                 hovertemplate=rel['name'] + '<extra></extra>'))
    fig.add_trace(go.Scatter(x=[0], y=[0], mode='markers+text', marker=dict(size=26, color='#262923'),
                             text=[person['name']], textposition='bottom center', name=person['name']))
    fig.update_layout(height=360, margin=dict(l=10, r=10, t=12, b=12), paper_bgcolor='#f6f4ee',
                      plot_bgcolor='#f6f4ee', showlegend=False, xaxis=dict(visible=False, range=[-1.6, 1.6]),
                      yaxis=dict(visible=False, range=[-1.45, 1.45], scaleanchor='x'))
    return fig


def show_people(db, show_fact):
    people = ui_rows(db, "SELECT * FROM entities WHERE kind='person' ORDER BY name")
    if not people:
        heading(t('Personas'), t('Los perfiles se publicarán cuando sus datos y relaciones estén cargados.'), t('Directorio'))
        st.info(t('Todavía no hay personas en el archivo.'))
        return
    selected = st.session_state.get('person')
    if selected and any(p['name'] == selected for p in people):
        person = next(p for p in people if p['name'] == selected)
        if st.button(t('← Volver a personas'), key='people_back'):
            st.session_state.pop('person', None)
            st.rerun()
        eyebrow(t('Perfil de persona'))
        heading(t(person['name']), t(' · '.join((x for x in (tr_data(person['role']), tr_data(person['affiliation'])) if x))))
        if person['bio']:
            st.write(t(tr_data(person['bio'])))
        if person['influence']:
            st.markdown(t('#### Influencia'))
            st.write(t(tr_data(person['influence'])))
        facts = ui_rows(db, 'SELECT * FROM facts WHERE entity_id=? ORDER BY id', (person['id'],))
        good = [f for f in facts if f['verification'] in ('verified', 'internal_source') and f['review'] != 'rejected']
        highlights = [f for f in good if f['field'] in {'h_index', 'citations', 'papers', 'companies_founded', 'capital_raised_by_companies_musd'}]
        relations = visible_relations(db, person['id'])
        companies = []
        for r in relations:  # one card per company even when two relations point to it (cofounded and leads)
            if r['kind'] == 'company' and r['type'] in FOUNDER_TYPES and r['other_id'] not in {c['other_id'] for c in companies}:
                companies.append(r)
        founded = [r for r in companies if r['type'] in {'founded', 'cofounded'}]
        capital_facts = []
        for company in companies:
            figures = ui_rows(db, f'''SELECT * FROM facts WHERE entity_id=? AND {VISIBLE}
                AND field LIKE 'capital_raised%' AND UPPER(unit)='MUSD' ORDER BY id''', (company['other_id'],))
            if figures:
                capital_facts.append(figures[-1])
        kpis = [(field_label(f['field']), fact_value(f)) for f in highlights]
        if founded and not any(f['field'] == 'companies_founded' for f in highlights):
            kpis.append(('Empresas fundadas', str(len({r['other_id'] for r in founded}))))
        if capital_facts and not any(f['field'] == 'capital_raised_by_companies_musd' for f in highlights):
            kpis.append(('Capital de sus empresas', f'{sum((float(f['value']) for f in capital_facts)):,.0f}{t(' millones de dólares')}'))
        if kpis:
            coverage(kpis)
            with st.expander(t('Fuentes de los indicadores')):
                for f in highlights + capital_facts:
                    show_fact(f)
                for company in founded:
                    st.write(t(f'{t(display_relation(company['type']))}: {company['name']}'))
        st.markdown(t('#### Empresas que fundó o dirige'))
        if companies:
            for company in companies:
                with st.container(border=True):
                    st.markdown(t(f'**{company['name']}** · {t(display_relation(company['type']))}'))
                    if company['outcome']:
                        st.caption(t(t('Resultado: ') + tr_data(company['outcome'])))
                    figures = ui_rows(db, f'SELECT * FROM facts WHERE entity_id=? AND {VISIBLE} ORDER BY id LIMIT 4', (company['other_id'],))
                    for f in figures:
                        st.caption(t(fact_summary(f) + f' · [f{t(f['id'])}]'))
                    if figures:
                        with st.expander(t('Ver fuentes de la empresa')):
                            for f in figures:
                                show_fact(f)
                    if not company.get('segment'):
                        st.caption(t('Sin ficha propia todavía: se conoce solo por esta relación.'))
                    elif st.button(t('Abrir empresa →'), key='person_company_' + str(company['other_id'])):
                        st.session_state['_open_company'] = company['name']
                        st.rerun()
        else:
            st.caption(t('No hay empresas fundadas o dirigidas con relación documentada.'))
        for kind, title in [('actor', 'Universidades y fondos'), ('event', 'Eventos')]:
            related = [r for r in relations if r['kind'] == kind]
            if related:
                st.markdown(t('#### ' + t(title)))
                for r in related:
                    st.write(t(f'{t(display_relation(r['type']))}: {r['name']}'))
        if relations:
            st.markdown(t('#### Red de relaciones'))
            st.plotly_chart(display_figure(ego_figure(person, relations[:12])), width='stretch', key='ego_' + str(person['id']))
        st.markdown(t('#### Evidencia de la persona'))
        if good:
            for f in good:
                show_fact(f)
        else:
            st.info(t('Todavía no hay cifras verificadas para esta persona.'))
        bad = [f for f in facts if f not in good]
        if bad:
            with st.expander(t(f'{t('No pasó la verificación (')}{t(len(bad))})')):
                for f in bad:
                    show_fact(f)
        return
    heading(t('Personas que mueven la robótica'), t('Fundadores, directivos e investigadores conectados con empresas y eventos.'), t('Directorio de personas'))
    events = person_events(db, people)
    choice = st.selectbox(t('Filtrar por evento'), ['Todos los eventos'] + events, format_func=localized_format())
    if choice != 'Todos los eventos':
        people = [p for p in people if any(r['kind'] == 'event' and r['name'] == choice for r in visible_relations(db, p['id']))]
    st.caption(t(f'{t(len(people))}{t(' personas')}'))
    for pair in [people[i:i + 2] for i in range(0, len(people), 2)]:
        cols = st.columns(2)
        for col, person in zip(cols, pair):
            with col:
                person_card(person, 'person_' + str(person['id']))
