"""Portable JSON and offline map exports."""
import hashlib
import json
from pathlib import Path

from .map_template import localized_template
from .i18n import TRANSLATIONS, load_translations
from .context import cited_fact_ids
from .store import ROOT, VISIBLE, find_entity, rows

PAIRS = [
    ('Universal Robots', 'Rethink Robotics', 'Par de brazos colaborativos'),
    ('Rethink Robotics', 'Robust AI', 'Mismo fundador, mismo mercado'),
    ('Mobileye', 'Mentee Robotics', 'Compra por 900 millones'),
    ('Mobileye', 'Waymo', 'Estructura de costos primero contra 13 años sin cerrarla'),
    ('Boston Dynamics', 'Unitree', 'Mismo producto, precio de 2 a 5 por ciento'),
    ('ANYbotics', 'Deep Robotics', 'Cuadrúpedo industrial de inspección, Suiza contra China'),
]
LABELS = {
    'construction': 'Construcción',
    'computer vision': 'Visión computacional',
    'quadrupeds': 'Cuadrúpedos', 'humanoids': 'Humanoides', 'inspection and field': 'Inspección y campo',
    'components': 'Componentes', 'robot software': 'Software para robots', 'defense': 'Defensa',
    'autonomous driving': 'Conducción autónoma', 'sensors and lidar': 'Sensores y lidar',
    'collaborative arms': 'Brazos colaborativos', 'consumer robotics': 'Robótica de consumo',
    'logistics and warehousing': 'Logística y almacén', 'robotics tools': 'Herramientas para robótica',
    'robotic prosthetics': 'Prótesis robóticas',
}
INVERSE_RELATIONS = {
    'founded': 'Fundada por', 'cofounded': 'Cofundada por', 'leads': 'Dirigida por',
    'professor_at': 'Profesor', 'researches_at': 'Investigador', 'invests_in': 'Inversionista',
    'board_member_of': 'Consejero', 'advises': 'Asesor', 'moderates': 'Moderador',
    'panelist_at': 'Panelista', 'alumnus_of': 'Exalumno', 'worked_at': 'Colaborador',
}


def snapshot(db):
    tables = ['entities', 'facts', 'grid', 'methods', 'entity_methods', 'relations', 'products', 'voices',
              'gaps', 'jobs', 'job_facts', 'segment_summaries', 'summary_versions']
    return {table: rows(db, f'SELECT * FROM {table}') for table in tables}


def export_json(db, path=ROOT / 'data/atlas_export.json'):
    data = snapshot(db)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return path


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _capital(facts):
    """Capital in MUSD for node size: the largest verified capital_raised figure in USD."""
    values = [_num(f['value']) for f in facts
              if f['field'].startswith('capital_raised') and (f['unit'] or '').upper() == 'MUSD']
    values = [v for v in values if v]
    return max(values) if values else None


def export_map(db, path=ROOT / 'map.html', lang='en'):
    entities = rows(db, 'SELECT * FROM entities ORDER BY name')
    facts = rows(db, f'SELECT * FROM facts WHERE {VISIBLE} ORDER BY id')
    voices = rows(db, f'SELECT * FROM voices WHERE {VISIBLE} ORDER BY id')
    grids = {g['entity_id']: g for g in rows(db, "SELECT * FROM grid WHERE review!='rejected'")}
    methods = {str(m['id']): m['name'] for m in rows(db, 'SELECT * FROM methods')}
    ent_methods = rows(db, 'SELECT * FROM entity_methods')
    visible_ids = {f['id'] for f in facts}
    relations = [r for r in rows(db, 'SELECT * FROM relations')
                 if r['fact_id'] is None or r['fact_id'] in visible_ids]
    products = rows(db, 'SELECT * FROM products')
    gaps = rows(db, 'SELECT * FROM gaps')
    summaries = {}
    for row in rows(db, "SELECT * FROM segment_summaries WHERE origin='synthesis'"):
        if cited_fact_ids(row['summary']) <= visible_ids:
            summaries.setdefault(row['segment'], []).append(row['summary'])
    byid = {e['id']: e for e in entities}
    related = {r['source_entity'] for r in relations} | {r['target_entity'] for r in relations}

    def slim(f):
        return {k: f.get(k) for k in ('id', 'field', 'value', 'unit', 'as_of', 'layer', 'claim', 'url', 'quote',
                                      'publisher', 'published', 'verification', 'derivation')}

    nodes, links = [], []
    for e in entities:
        fs = [slim(f) for f in facts if f['entity_id'] == e['id']]
        base = {'id': e['name'], 'eid': e['id'], 'country': e['country'], 'outcome': e['outcome'],
                'status': e['status'], 'who_pays': e['who_pays'], 'business_model': e['business_model'],
                'notes': e['notes'], 'founded': e['founded_year'], 'facts': fs,
                'role': e['role'], 'affiliation': e['affiliation'], 'influence': e['influence'],
                'bio': e['bio'],
                'voices': [slim(v) | {'claim': v['claim'], 'stance': v['stance']} for v in voices
                           if v['entity_id'] == e['id']],
                'relations': [{'type': r['type'], 'target': byid[r['target_entity']]['name']}
                              for r in relations if r['source_entity'] == e['id'] and r['target_entity'] in byid]
                + [{'type': INVERSE_RELATIONS.get(r['type'], r['type'].replace('_', ' ').capitalize()),
                    'target': byid[r['source_entity']]['name']}
                   for r in relations if r['target_entity'] == e['id'] and r['source_entity'] in byid]}
        if e['kind'] in ('person', 'event'):
            companies = [byid[r['target_entity']]['name'] for r in relations
                         if r['source_entity'] == e['id'] and r['target_entity'] in byid
                         and byid[r['target_entity']]['kind'] == 'company']
            nodes.append(base | {'kind': e['kind'], 'companies': companies})
            continue
        if not e['segment']:
            if e['id'] in related or base['facts'] or base['voices']:
                nodes.append(base | {'kind': 'actor'})
            continue
        years = next((f['value'] for f in fs if f['field'] == 'years_to_first_paying_customer'), None)
        mid = next((m['method_id'] for m in ent_methods if m['entity_id'] == e['id']), None)
        nodes.append(base | {
            'kind': 'company', 'segment': e['segment'], 'segment_label': LABELS.get(e['segment'], e['segment']),
            'capital': _capital(fs), 'years': years, 'method': mid,
            'method_ids': [m['method_id'] for m in ent_methods if m['entity_id'] == e['id']],
            'grid': grids.get(e['id']) or {},
            'products': [{'name': p['name'], 'price_usd': p['price_usd'] if p['price_fact_id'] in visible_ids else None, 'notes': p['notes']}
                         for p in products if p['entity_id'] == e['id']],
            'gaps': [g['text'] for g in gaps if g['entity_id'] == e['id']],
        })
        links.append({'source': e['name'], 'target': 'seg:' + e['segment'], 'kind': 'segment'})
    names = {n['id'] for n in nodes}
    segments = sorted({n['segment'] for n in nodes if n['kind'] == 'company'})
    for s in segments:
        label = LABELS.get(s, s)
        seg_facts = [slim(f) for f in facts if f['entity_id'] is None and f['segment'] == s]
        seg_voices = [slim(v) | {'claim': v['claim'], 'stance': v['stance']} for v in voices
                      if v['entity_id'] is None and v['segment'] == s]
        nodes.append({'id': 'seg:' + s, 'kind': 'segment', 'label': label, 'summaries': summaries.get(s, []),
                      'facts': seg_facts, 'voices': seg_voices,
                      'count': sum(1 for n in nodes if n.get('segment') == s)})
    for m in rows(db, 'SELECT * FROM methods'):
        if str(m['id']).isdigit():
            nodes.append({'id': 'met:' + str(m['id']), 'kind': 'method', 'num': m['id'], 'label': m['name'],
                          'requires': m['requires'], 'no_capital': bool(m['no_capital'])})
    for m in ent_methods:
        e = byid.get(m['entity_id'])
        if e and e['name'] in names and str(m['method_id']).isdigit():
            links.append({'source': e['name'], 'target': 'met:' + str(m['method_id']), 'kind': 'method'})
    def resolve(name):
        eid = find_entity(db, name)
        return byid[eid]['name'] if eid in byid else name
    pairs = [(resolve(a), resolve(b), why) for a, b, why in PAIRS]
    links += [{'source': a, 'target': b, 'kind': 'pair', 'label': why} for a, b, why in pairs if a in names and b in names]
    for r in relations:
        a, b = byid.get(r['source_entity']), byid.get(r['target_entity'])
        if a and b and a['name'] in names and b['name'] in names:
            links.append({'source': a['name'], 'target': b['name'], 'kind': 'relation', 'label': r['type']})
    panel_events = [e['name'] for e in entities if e['kind'] == 'event' and 'IROS' in e['name'].upper()]
    stats = {
        'companies': sum(1 for n in nodes if n['kind'] == 'company'),
        'people': sum(1 for n in nodes if n['kind'] == 'person'),
        'facts': len(facts), 'voices': len(voices), 'segments': len(segments),
        'verified': sum(1 for f in facts if f['verification'] == 'verified'),
    }
    d3 = (ROOT / 'vendor/d3.v7.min.js').read_text()
    if lang == 'en':
        overlay = load_translations()
        def prose(text):
            if not isinstance(text, str):
                return text
            key = hashlib.sha1(text.strip().encode()).hexdigest()[:16]
            return overlay.get(key, TRANSLATIONS.get(text, text))
        def localize(node):
            for key, value in node.items():
                if key in {'quote', 'url', 'source_url', 'id', 'eid', 'name', 'segment',
                           'kind', 'layer', 'type', 'verdict_class', 'method_ids', 'target'}:
                    continue
                if isinstance(value, dict):
                    localize(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            localize(item)
                    if key in {'gaps', 'summaries'}:
                        node[key] = [prose(item) for item in value]
                elif isinstance(value, str):
                    node[key] = prose(value)
        for node in nodes:
            localize(node)
        for link in links:
            if link.get('kind') == 'pair':
                link['label'] = prose(link['label'])
        methods = {key: prose(value) for key, value in methods.items()}
    payload = json.dumps({'nodes': nodes, 'links': links, 'methods': methods,
                          'panel_event': panel_events[0] if panel_events else None,
                          'stats': stats}, ensure_ascii=False).replace('</', '<\\/')
    html = localized_template(lang).replace('/*__D3__*/', d3).replace('/*__DATA__*/', payload)
    Path(path).write_text(html)
    return path
