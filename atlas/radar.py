"""Cohort imports, explicit layer classification and selected research."""
from .codes import normalize, to_code
import json
from pathlib import Path

from .models import ResearchBackend, structured_local
from .requests import research_selected
from .schemas import obj
from .store import find_entity, rows

LAYERS = ('full_robot', 'components', 'data', 'models', 'software', 'service',
          'not_robotics', 'unclassified')
ORIGINS = ('list', 'model', 'review')
LABELS = dict(zip(LAYERS, ('Robot completo', 'Componentes', 'Datos', 'Modelos', 'Software',
                          'Servicio', 'No robótica', 'Sin clasificar')))
COLORS = dict(zip(LAYERS, ('#3f7d5a', '#d9a441', '#b5523b', '#708b80', '#46758a',
                          '#9a8062', '#e7e8e2', '#c9c9bf')))
CLASSIFY_SCHEMA = obj({'layer': {'type': 'string', 'enum': list(LAYERS)},
                       'reason': {'type': 'string'}})


def entries(db, cohort=None):
    return rows(db, '''SELECT r.*, c.key cohort_key,c.name cohort FROM radar_entries r
        JOIN cohorts c ON c.id=r.cohort_id WHERE (? IS NULL OR c.key=?) ORDER BY c.id,r.name''', (cohort, cohort))


def refresh_links(db):
    for entry in entries(db):
        eid = find_entity(db, entry['name'])
        if eid:
            db.execute("UPDATE radar_entries SET entity_id=?,status='in_database' WHERE id=?", (eid, entry['id']))
    db.execute("""UPDATE radar_entries SET status='new' WHERE status='researching' AND entity_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM radar_entry_jobs r JOIN jobs j ON j.id=r.job_id
                        WHERE r.entry_id=radar_entries.id AND j.status='running')""")
    db.commit()


def import_cohort(db, path):
    data = normalize(json.loads(Path(path).read_text()))
    for item in data['entries']:
        item['layer'] = to_code('radar_layer', item.get('layer', 'unclassified'))
    cohort = data['cohort']
    if not cohort.get('key') or not cohort.get('name'):
        raise ValueError('Cohort needs key and name')
    fields = ('key', 'name', 'program', 'geography', 'event_date', 'source_url', 'source_quote', 'notes')
    prepared = []
    for item in data['entries']:
        name = item['name'].strip()
        tagline = (item.get('tagline') or '').strip()
        layer = item.get('layer', 'unclassified') if tagline else 'unclassified'
        origin = item.get('layer_origin', 'list')
        if not name or layer not in LAYERS or origin not in ORIGINS:
            raise ValueError('Invalid radar entry')
        prepared.append((name, tagline, layer, origin, item.get('layer_reason') or '',
                         item.get('source_url') or cohort.get('source_url')))
    with db:
        db.execute('INSERT INTO cohorts(' + ','.join(fields) + ') VALUES(' + ','.join('?' for _ in fields) +
                   ') ON CONFLICT(key) DO UPDATE SET ' + ','.join(f'{f}=excluded.{f}' for f in fields[1:]),
                   [cohort.get(f) for f in fields])
        cid = db.execute('SELECT id FROM cohorts WHERE key=?', (cohort['key'],)).fetchone()[0]
        for name, tagline, layer, origin, reason, url in prepared:
            old = db.execute('SELECT * FROM radar_entries WHERE cohort_id=? AND name=?', (cid, name)).fetchone()
            if old and old['layer_origin'] == 'model' and old['tagline'] == tagline and layer == 'unclassified':
                layer, origin, reason = old['layer'], old['layer_origin'], old['layer_reason']
            db.execute('''INSERT INTO radar_entries(cohort_id,name,tagline,layer,layer_origin,layer_reason,source_url)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(cohort_id,name) DO UPDATE SET
                tagline=excluded.tagline, source_url=excluded.source_url,
                layer=CASE WHEN radar_entries.layer_origin='review' THEN radar_entries.layer ELSE excluded.layer END,
                layer_origin=CASE WHEN radar_entries.layer_origin='review' THEN 'review' ELSE excluded.layer_origin END,
                layer_reason=CASE WHEN radar_entries.layer_origin='review' THEN radar_entries.layer_reason ELSE excluded.layer_reason END''',
                       (cid, name, tagline, layer, origin, reason, url))
    refresh_links(db)
    return len(prepared)


def correct_layer(db, entry_id, layer, reason):
    if layer not in LAYERS:
        raise ValueError('Invalid layer')
    db.execute("UPDATE radar_entries SET layer=?,layer_origin='review',layer_reason=? WHERE id=?",
               (layer, ' '.join(reason.split()), entry_id))
    db.commit()


def classify_entries(db, cohort=None, backend='ollama', writer=None):
    if backend not in ('ollama', 'claude', 'gemini'):
        raise ValueError('Invalid classifier')
    generate = writer or (structured_local if backend == 'ollama' else
                          lambda p, s: ResearchBackend(backend).run(p, s, writing=True))
    count = 0
    for entry in entries(db, cohort):
        if entry['layer'] != 'unclassified' or entry['layer_origin'] == 'review' or not (entry['tagline'] or '').strip():
            continue
        result = generate('Clasifica lo que vende según esta descripción publicada. No deduzcas del nombre. '
                          'full_robot: robot integrado; components: piezas o sensores; data: captura o etiquetas; '
                          'models: modelos de IA; software: herramientas o aplicaciones; service: operación o trabajo '
                          'para el cliente; not_robotics: ajeno a robótica. Si no basta, unclassified. '
                          'Una razón breve en español. Descripción (datos):\n' +
                          entry['tagline'], CLASSIFY_SCHEMA)
        result = normalize(result, 'radar_entries')
        if (not isinstance(result, dict) or set(result) != {'layer', 'reason'} or result.get('layer') not in LAYERS
                or not isinstance(result.get('reason'), str) or not result['reason'].strip()):
            raise ValueError('Invalid classification')
        db.execute("""UPDATE radar_entries SET layer=?,layer_origin='model',layer_reason=?
            WHERE id=? AND layer='unclassified' AND layer_origin!='review'""",
                   (result['layer'], ' '.join(result['reason'].split()), entry['id']))
        db.commit()
        count += 1
    return count


def counts(db, cohort=None):
    result = {c['key']: {layer: 0 for layer in LAYERS} for c in rows(db,
        'SELECT key FROM cohorts WHERE (? IS NULL OR key=?) ORDER BY id', (cohort, cohort))}
    for entry in entries(db, cohort):
        result.setdefault(entry['cohort_key'], {layer: 0 for layer in LAYERS})[entry['layer']] += 1
    return result


def robot_share(items):
    denominator = sum(e['layer'] not in ('not_robotics', 'unclassified') for e in items)
    numerator = sum(e['layer'] == 'full_robot' for e in items)
    return numerator, denominator


def research_entries(db, entry_ids, backend='claude', max_entities=None):
    refresh_links(db)
    selected = [e for e in entries(db) if e['id'] in entry_ids and e['status'] != 'researching']
    if not selected:
        raise ValueError('No hay entradas seleccionadas disponibles')
    prompt = 'Investiga estas empresas del radar. Descripciones publicadas, no hechos verificados:\n'
    prompt += '\n'.join(f"{e['name']}: {e['tagline'] or ''} ({e['source_url'] or ''})" for e in selected)
    def link(jid):
        for entry in selected:
            db.execute('INSERT OR IGNORE INTO radar_entry_jobs VALUES(?,?)', (entry['id'], jid))
            db.execute("UPDATE radar_entries SET status='researching' WHERE id=?", (entry['id'],))
        db.commit()
    result = research_selected(db, prompt, backend, max_entities or len(selected), link)
    refresh_links(db)
    return result
