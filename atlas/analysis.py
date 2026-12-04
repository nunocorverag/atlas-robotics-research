"""Evidence-bound Spanish analysis reports."""
from .codes import normalize, to_code
import json
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from .i18n import localize_document, model_language
from .config import load
from .interface import field_label
from .context import FACT_SELECT, cited_fact_ids
from .embeddings import rank
from .models import ResearchBackend, classify, structured_local
from .pipeline import _fact_line, finish, log, start
from .schemas import ANALYSIS_SCHEMA
from .store import ROOT, VISIBLE, norm, rows
from .verify import unsupported_numbers

CLASSES = ('pass', 'partial', 'fail', 'insufficient')
RULES = ('Escribe en español, breve y concreto. Sin rayas largas ni medias. Cifras en dígitos. '
         'Sin verbos de reporte como dijo que o mencionó. Analiza, no describas fuentes. '
         'Nada de frases infladas. Cada cifra y afirmación factual lleva [fID] de la evidencia. '
         'No inventes, no calcules cifras. Usa sin dato cuando falta evidencia. '
         'Cada lección empieza con una frase afirmativa que se mostrará en negritas.')


CLASS_RULES = (
    'pass: la empresa ya cerró el plazo con ventas propias que se repiten; es rentable o se sostiene sola. '
    'partial: hay venta repetida real o éxito en un nicho, pero no alcanza a pagar la empresa, depende todavía de '
    'capital externo, o el veredicto pone una salvedad fuerte (pero, aunque, solo en un nicho, parcialmente). '
    'fail: el plazo no se cerró: quiebra, cierre, venta forzada, adquirida antes de demostrar venta repetida, '
    'o depende por completo de capital o subsidio. '
    'insufficient: no hay evidencia suficiente para juzgar, no aplica (distribuidor, vitrina de marca, pivote) o el texto es nulo.')


def verdict_class(text, model=None, context=''):
    """Classify a grid verdict. Obvious cases by rule; the rest by the local model with explicit definitions."""
    if not text:
        return 'insufficient'
    clean = to_code('verdict_classes', norm(text))
    if clean.startswith(('null', 'no aplica', 'no hay base', 'no_data', 'insufficient')):
        return 'insufficient'
    explicit = clean.startswith(('fail', 'pass', 'partial'))  # the verdict states itself first
    if clean.startswith('fail'):
        return 'fail'
    if not explicit and any(x in clean for x in ('no hay base suficiente', 'no se puede cerrar', 'no se puede calificar',
                                                  'falta evidencia', 'sin base suficiente')):
        return 'insufficient'
    if model:
        try:
            answer = norm(model('Clasifica el veredicto de la rejilla en una sola etiqueta exacta: pass, partial, '
                                'fail o insufficient. Definiciones: ' + CLASS_RULES + ' Responde solo la etiqueta.\n'
                                + (f'Contexto: {context}\n' if context else '') + 'Veredicto: ' + text)).strip(' .')
            answer = to_code('verdict_classes', answer)
            for label in ('fail', 'insufficient', 'partial', 'pass'):
                if answer.startswith(label):
                    return label
        except (OSError, ValueError):
            pass
    contrast = re.search(r'\b(pero|aunque|sin embargo|solo en|parcialmente)\b', clean)
    if re.search(r'\bno pasa\b|\bno supera\b|\bfracasa\b|\bquiebra\b|\binsolvencia\b', clean):
        return 'fail'
    if re.search(r'\bparcial', clean) or (contrast and re.search(r'\bpasa\b', clean)):
        return 'partial'
    if re.search(r'\bpasa\b|\bsupera\b|\bsostenible\b|\brentable\b', clean):
        return 'pass'
    return 'insufficient'


def fill_verdict_classes(db, model=None):
    model = model or classify
    count = 0
    for g in rows(db, "SELECT g.*, e.name, e.outcome FROM grid g JOIN entities e ON e.id=g.entity_id "
                      "WHERE g.verdict_class IS NULL OR g.verdict_class=''"):
        context = f"{g['name']}; resultado: {g['outcome'] or 'no_data'}; venta repetida: {g.get('q2_repeat_sale') or 'no_data'}"
        db.execute('UPDATE grid SET verdict_class=? WHERE entity_id=?',
                   (verdict_class(g['verdict'], model, context), g['entity_id']))
        count += 1
    db.commit()
    return count


def resolve_scope(db, request, segment=None, companies=None):
    all_companies = rows(db, "SELECT * FROM entities WHERE kind='company' AND segment IS NOT NULL ORDER BY name")
    if companies:
        wanted = {norm(x) for x in companies}
        chosen = [e for e in all_companies if norm(e['name']) in wanted]
        if len(chosen) != len(wanted):
            raise ValueError('Unknown company in comparison')
        return chosen
    segments = {e['segment'] for e in all_companies}
    match = segment or next((s for s in segments if norm(s) in norm(request) or norm(request) == norm(s)), None)
    if match:
        return [e for e in all_companies if e['segment'] == match]
    named = [e for e in all_companies if norm(e['name']) in norm(request)]
    people = [e for e in rows(db, "SELECT * FROM entities WHERE kind='person'") if norm(e['name']) in norm(request)]
    if people:
        ids = [p['id'] for p in people]
        marks = ','.join('?' for _ in ids)
        related = {r['company_id'] for r in rows(db, f'''SELECT CASE WHEN s.kind='company' THEN s.id ELSE t.id END company_id
            FROM relations r JOIN entities s ON s.id=r.source_entity JOIN entities t ON t.id=r.target_entity
            WHERE (s.id IN ({marks}) OR t.id IN ({marks})) AND (s.kind='company' OR t.kind='company')''', ids + ids)}
        named.extend(e for e in all_companies if e['id'] in related and e not in named)
    if named:
        return named[:25]
    return rank(db, request, all_companies, 'entity',
                lambda e: ' '.join(str(e.get(k) or '') for k in ('name', 'segment', 'country', 'who_pays', 'business_model')), 25)


def evidence_pack(db, scope):
    ids = [e['id'] for e in scope]
    if not ids:
        raise ValueError('No companies in scope')
    marks = ','.join('?' for _ in ids)
    facts = rows(db, FACT_SELECT + f' AND f.entity_id IN ({marks}) ORDER BY f.id', ids)
    segments = sorted({e['segment'] for e in scope})
    smarks = ','.join('?' for _ in segments)
    facts += rows(db, FACT_SELECT + f' AND f.entity_id IS NULL AND f.segment IN ({smarks}) ORDER BY f.id', segments)
    grids = rows(db, f"SELECT e.name,g.* FROM grid g JOIN entities e ON e.id=g.entity_id WHERE e.id IN ({marks}) AND g.review!='rejected'", ids)
    voices = rows(db, f"SELECT * FROM voices WHERE entity_id IN ({marks}) AND {VISIBLE} ORDER BY id", ids)
    gaps = rows(db, f'SELECT * FROM gaps WHERE entity_id IN ({marks}) OR segment IN ({smarks})', ids + segments)
    relations = rows(db, f'''SELECT s.name source,r.type,t.name target FROM relations r
        JOIN entities s ON s.id=r.source_entity JOIN entities t ON t.id=r.target_entity
        WHERE (s.id IN ({marks}) OR t.id IN ({marks}))
        AND (r.fact_id IS NULL OR r.fact_id IN (SELECT id FROM facts WHERE {VISIBLE}))''', ids + ids)
    methods = rows(db, f'''SELECT e.name company,m.name,m.requires FROM entity_methods em
        JOIN entities e ON e.id=em.entity_id JOIN methods m ON m.id=em.method_id WHERE e.id IN ({marks})''', ids)
    summaries = rows(db, f"SELECT segment,summary FROM segment_summaries WHERE segment IN ({smarks}) AND origin='synthesis'", segments)
    visible = {f['id'] for f in facts}
    summaries = [s for s in summaries if cited_fact_ids(s['summary']) <= visible]
    short = lambda value, length=170: re.sub(r'\s+', ' ', str(value or '')).strip()[:length]
    lines = [f'Pedido: {", ".join(e["name"] for e in scope)}',
             'Hechos verificados. Solo la CITA está verificada contra la fuente; el RESUMEN lo escribió un '
             'investigador y puede traer datos extra que no están en la cita: no afirmes nada que solo esté en el resumen.']
    lines += [f'[f{f["id"]}] {short(f.get("name") or f.get("segment"), 55)}: '
              f'{f["field"]}={f["value"]} {f.get("unit") or ""} (dato a {f.get("as_of") or "s/f"}); '
              f'CITA: {short(f.get("quote"), 200)}; resumen: {short(f.get("claim"), 140)}' for f in facts]
    lines += ['Perfiles (no sostienen cifras):']
    for e in scope:
        lines.append(f'[e{e["id"]}] {e["name"]}: {short(e.get("who_pays"))}; {short(e.get("business_model"))}; resultado: {e.get("outcome") or "no_data"}')
    lines += ['Rejilla:'] + [f'{g["name"]}: ' + '; '.join(f'{k}: {short(g.get(k), 130) or "no_data"}' for k in ('q1_time', 'q2_repeat_sale', 'q3_substitute', 'q4_margin', 'verdict', 'verdict_class')) for g in grids]
    lines += ['Voces verificadas:'] + [f'{short(v["claim"])} ({short(v["publisher"], 50)}; {v["url"]})' for v in voices]
    lines += ['Huecos:'] + [short(g['text'], 120) for g in gaps[:30]]
    if len(gaps) > 30:
        lines.append('Hay otros huecos en la base; pide investigación antes de cerrar una conclusión general.')
    lines += ['Relaciones:'] + [f'{r["source"]}: {r["type"]} {r["target"]}' for r in relations]
    lines += ['Métodos:'] + [f'{m["company"]}: {m["name"]}, {m["requires"]}' for m in methods]
    lines += ['Síntesis previas (contexto, verificar citas):'] + [short(s['summary'], 600) for s in summaries]
    return facts, '\n'.join(lines)


def validate(data):
    data = normalize(data)
    def walk(value, schema, path='root'):
        kind = schema['type']
        if kind == 'object':
            if not isinstance(value, dict) or set(value) != set(schema['required']):
                raise ValueError(f'Invalid schema at {path}')
            for key, child in schema['properties'].items():
                walk(value[key], child, path + '.' + key)
        elif kind == 'array':
            if not isinstance(value, list):
                raise ValueError(f'Expected list at {path}')
            for i, child in enumerate(value):
                walk(child, schema['items'], f'{path}[{i}]')
        elif kind == 'string' and not isinstance(value, str):
            raise ValueError(f'Expected text at {path}')
        elif kind == 'integer' and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError(f'Expected integer at {path}')
    walk(data, ANALYSIS_SCHEMA)
    if len(data['opening']) != 2 or not 3 <= len(data['parts']) <= 6:
        raise ValueError('Analysis needs two opening paragraphs and 3 to 6 parts')
    for row in data['grid_rows']:
        if row['verdict_class'] not in CLASSES:
            row['verdict_class'] = verdict_class(row['verdict_class'] + ' ' + row['verdict'])
    return data


def paragraphs(data):
    refs = [('title', None), ('deck', None), *[('opening', i) for i in range(len(data['opening']))]]
    for i, part in enumerate(data['parts']):
        refs.append((f'heading.{i}', None))
        refs += [(f'parts.{i}', j) for j in range(len(part['paragraphs']))]
    for i, row in enumerate(data['grid_rows']):
        refs += [(f'grid_rows.{i}', key) for key in ('time', 'repeat_sale', 'substitute', 'margin', 'verdict')]
    for i, _ in enumerate(data['lessons']):
        refs += [(f'lessons.{i}', key) for key in ('lesson', 'evidence')]
    refs += [('missing', i) for i in range(len(data['missing']))]
    refs += [('questions', i) for i in range(len(data['questions']))]
    def get(ref):
        section, index = ref
        if section in ('title', 'deck'): return data[section]
        if section in ('opening', 'missing', 'questions'): return data[section][index]
        kind, num = section.split('.')
        if kind == 'heading': return data['parts'][int(num)]['heading']
        node = data[kind][int(num)]
        return node['paragraphs'][index] if kind == 'parts' else node[index]
    def put(ref, value):
        section, index = ref
        if section in ('title', 'deck'): data[section] = value
        elif section in ('opening', 'missing', 'questions'): data[section][index] = value
        else:
            kind, num = section.split('.')
            if kind == 'heading':
                data['parts'][int(num)]['heading'] = value
                return
            node = data[kind][int(num)]
            if kind == 'parts': node['paragraphs'][index] = value
            else: node[index] = value
    return refs, get, put


REPAIR_RULES = ('Escribe en español, breve y concreto. Sin rayas largas ni medias. Cifras en dígitos. '
                'Sin verbos de reporte. Cada cifra lleva [fID] de la evidencia. No inventes ni calcules cifras. '
                'Sin negritas ni asteriscos ni viñetas: el formato lo pone el documento.')


def field_kind(ref):
    """What kind of text a paragraph reference points to, so a repair keeps its shape."""
    section, index = ref if ref else ('', None)
    if section.startswith('grid_rows'):
        return 'celda de tabla, máximo 25 palabras, una o dos frases'
    if section.startswith('lessons') and index == 'lesson':
        return 'la lección: una sola frase afirmativa, máximo 20 palabras'
    if section.startswith('lessons'):
        return 'la evidencia de una lección: 2 o 3 frases con sus citas'
    if section in ('missing', 'questions'):
        return 'una viñeta: una sola frase, máximo 30 palabras'
    if section.startswith('heading') or section in ('title', 'deck'):
        return 'un título o subtítulo: una frase corta sin cifras si no hace falta'
    return 'un párrafo de 2 a 5 frases'


def strip_markup(text):
    """Models sometimes add their own bold, bullets or headings; the renderer owns formatting."""
    text = re.sub(r'\*\*+', '', text or '')
    text = re.sub(r'^\s*[-*#]+\s*', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def unsupported_years(text, facts):
    """Years in a sentence that none of its cited facts carries in the quote, as_of or published date.

    Agent-written claims sometimes add a year the source never says ("rentable desde 2020")."""
    by_id = {f['id']: f for f in facts}
    bad = []
    for sentence in re.split(r'(?<=[.!?])\s+', text or ''):
        years = set(re.findall(r'(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)', re.sub(r'\[[fe]\d+[^\]]*\]', '', sentence)))
        cited = [by_id[i] for i in cited_fact_ids(sentence) if i in by_id]
        if not years or not cited:
            continue
        support = ' '.join(f"{f.get('quote') or ''} {f.get('as_of') or ''} {f.get('published') or ''}" for f in cited)
        bad += [y for y in sorted(years) if y not in support]
    return bad


def guard_text(text, facts):
    known = {f['id'] for f in facts}
    return {'unsupported_numbers': unsupported_numbers(text, facts),
            'unsupported_years': unsupported_years(text, facts),
            'missing_ids': sorted(cited_fact_ids(text) - known),
            'dash': any(d in text for d in ('\u2014', '\u2013'))}


def guard_report(data, facts, scope, regenerate=None):
    refs, get, put = paragraphs(data)
    flagged = {}
    for ref in refs:
        errors = guard_text(get(ref), facts)
        if any(errors.values()) and regenerate:
            put(ref, regenerate(get(ref), errors, ref))
            errors = guard_text(get(ref), facts)
        if any(errors.values()):
            flagged[str(ref)] = errors
    allowed = {norm(e['name']) for e in scope}
    if len(data['grid_rows']) != len(scope) or {norm(r['company']) for r in data['grid_rows']} != allowed:
        flagged['grid_scope'] = 'Grid rows must match companies in scope'
    unknown = sorted(set(data['cited_fact_ids']) - {f['id'] for f in facts})
    if unknown:
        flagged['cited_fact_ids'] = unknown
    return flagged


def slug_title(url):
    """A readable title from an article URL slug ("unitree-shares-down-53-from-ipo-debut"), else None.

    The bibliography identifies a source; it must not summarize what the source says (rule 15)."""
    parts = [p for p in urlparse(url or '').path.split('/') if p]
    for part in reversed(parts):
        part = re.sub(r'\.(html?|php|aspx?|shtml)$', '', part)
        words = [w for w in re.split(r'[-_]+', part) if w and not re.fullmatch(r'[0-9a-f]{8,}', w)]
        if len(words) >= 4 and not part.isdigit():
            title = ' '.join(words).capitalize()
            for acronym in ('ipo', 'ai', 'ceo', 'us', 'u s', 'eu', 'ucsd', 'nasa', 'dji', 'sec', 'star'):
                title = re.sub(rf'\b{acronym}\b', acronym.upper().replace('U S', 'U.S.'), title)
            return title
    return None


def sources(facts, ids):
    seen, entries, weak = set(), [], []
    for f in facts:
        if f['id'] not in ids: continue
        url = f.get('url') or ''
        dedupe_key = url or f'fact:{f["id"]}'  # the same page cited for several figures counts once
        if dedupe_key in seen: continue
        seen.add(dedupe_key)
        internal = re.search(r'semana_(\d+)\.md', url)
        if internal:
            entry = 'Nuño, Gustavo. Notas de investigación internas de la estancia, no públicas.'
        elif url and not url.startswith('http'):
            entry = 'Material de trabajo de la estancia, ' + Path(url).stem.replace('_', ' ') + '.'
        else:
            parsed = urlparse(url)
            title = f.get('title') or slug_title(url)
            path = parsed.path.strip('/')
            where = parsed.netloc + ('/' + path if path and not title and len(path) < 60 else '')
            entry = '. '.join(x for x in (f.get('publisher'), title, f.get('published'), where) if x) + '.'
        entries.append(entry)
        if f.get('layer') in ('company', 'press'):
            weak.append(f.get('name') or f.get('publisher') or 'fuente')
    caveat = ('Algunas cifras de ' + ', '.join(dict.fromkeys(weak)) +
              ' provienen de declaraciones de la propia empresa o de prensa y no tienen verificación independiente.') if weak else ''
    return entries, caveat


def render(data, facts, flagged, cited=True):
    cfg = load()['report']
    def clean(s):
        s = strip_markup(s)
        if not cited:
            s = re.sub(r'\s*\[[fe]\d+(?:\s*[,;]\s*[fe]\d+)*\]', '', s)
        s = re.sub(r'(?<!\.)\.\.(?!\.)', '.', s.replace('  ', ' ').replace(' .', '.'))  # "EE.UU.." after a citation
        return s.strip()
    lines = [cfg['author'], '', '# ' + clean(data['title']), '', clean(data['deck']), '']
    lines += [clean(p) + '\n' for p in data['opening']]
    lines += ['---', '']
    for i, part in enumerate(data['parts'], 1):
        lines += [f'## Parte {i}. {clean(part["heading"])}', '']
        lines += [clean(p) + '\n' for p in part['paragraphs']]
    lines += ['## Rejilla', '', '| Empresa | Plazo | Venta repetida | Sustituto | Margen | Veredicto | Clase |', '|---|---|---|---|---|---|---|']
    for row in data['grid_rows']:
        lines.append('| ' + ' | '.join(clean(str(row[k])).replace('|', '/') for k in ('company', 'time', 'repeat_sale', 'substitute', 'margin', 'verdict', 'verdict_class')) + ' |')
    lines += ['', '## Observaciones y conclusiones', '']
    for item in data['lessons']:
        lines.append(f'**{clean(item["lesson"])}** {clean(item["evidence"])}\n')
    lines += ['## Lo que todavía falta', ''] + ['- ' + clean(x) for x in data['missing']]
    lines += ['', '## Preguntas abiertas', ''] + ['- ' + clean(x) for x in data['questions']]
    refs, get, _ = paragraphs(data)
    used = cited_fact_ids('\n'.join(get(ref) for ref in refs))
    entries, caveat = sources(facts, used)
    lines += ['', '## Fuentes', ''] + ['- ' + x for x in entries] + ['', caveat]
    if flagged:
        lines += ['', '## Revisión editorial', '', 'Los siguientes pasajes requieren revisión antes de entregar este documento:']
        lines += ['- ' + key + ': ' + json.dumps(value, ensure_ascii=False) for key, value in flagged.items()]
    return '\n'.join(lines).strip() + '\n'


def fallback_analysis(db, scope, facts, request):
    """Conservative local report when the small model only fills schema placeholders."""
    by_entity = {}
    for fact in facts:
        by_entity.setdefault(fact.get('entity_id'), []).append(fact)
    groups = [[], [], []]
    for entity in scope:
        for fact in by_entity.get(entity['id'], [])[:2]:
            detail = (fact.get('claim') or f"{field_label(fact['field'])}: {fact['value']} {fact.get('unit') or ''}").strip().rstrip('.')
            sentence = f"En {entity['name']}: {detail} [f{fact['id']}]."
            index = 0 if any(x in fact['field'] for x in ('revenue', 'capital', 'income')) else 1
            groups[index].append(sentence)
    for fact in by_entity.get(None, [])[:3]:
        groups[2].append(f"En el segmento, {fact.get('claim') or fact['field'] + ': ' + fact['value']} [f{fact['id']}].")
    groups[2].append('La evidencia disponible no permite cerrar el margen de cada venta repetida para todo el segmento.')
    grids = {g['entity_id']: g for g in rows(db, "SELECT * FROM grid WHERE review!='rejected'")}
    grid_rows = []
    for entity in scope:
        grid = grids.get(entity['id'], {})
        grid_rows.append({'company': entity['name'], 'time': grid.get('q1_time') or 'no_data',
                          'repeat_sale': grid.get('q2_repeat_sale') or 'no_data',
                          'substitute': grid.get('q3_substitute') or 'no_data',
                          'margin': grid.get('q4_margin') or 'no_data',
                          'verdict': grid.get('verdict') or 'no_data',
                          'verdict_class': grid.get('verdict_class') if grid.get('verdict_class') in CLASSES else 'insufficient'})
    single_segment = len({e['segment'] for e in scope}) == 1 and len(scope) > 3
    return {'title': strip_markup(request) if not single_segment else 'Análisis de ' + scope[0]['segment'],
            'deck': 'La evidencia permite comparar casos y deja abierta la prueba del margen.',
            'opening': ['La rejilla separa plazo, repetición de la venta, sustituto y margen. Los datos disponibles varían entre empresas.',
                        'Las cifras siguientes conservan su fuente. Las respuestas sin una cifra comprobable quedan como sin dato.'],
            'parts': [{'heading': 'Capital e ingresos', 'paragraphs': groups[0] or ['No hay cifras visibles para comparar capital e ingresos.']},
                      {'heading': 'Casos con cifras verificadas', 'paragraphs': groups[1] or ['No hay cifras visibles para cerrar estos casos.']},
                      {'heading': 'Lectura de la rejilla', 'paragraphs': groups[2]}],
            'grid_rows': grid_rows,
            'lessons': [{'lesson': 'Una venta documentada no demuestra que la estructura se pague.',
                         'evidence': 'La rejilla deja el margen como sin dato cuando no hay evidencia suficiente para cerrar esa pregunta.'}],
            'missing': ['Margen por venta repetida y costo de estructura comparable entre empresas.'],
            'questions': ['¿Qué comprador repite la compra y cuánto margen deja cada contrato?'],
            'cited_fact_ids': [f['id'] for f in facts if f'[f{f["id"]}]' in '\n'.join(sum(groups, []))]}


def low_quality(data, scope, facts):
    names = {norm(e['name']) for e in scope}
    rows_match = {norm(r['company']) for r in data['grid_rows']} == names and len(data['grid_rows']) == len(scope)
    narrative = [data['title'], data['deck'], *data['opening']]
    narrative += [p for part in data['parts'] for p in part['paragraphs']]
    label_only = sum(norm(p) in CLASSES or norm(p) == 'no_data' for p in narrative) > len(narrative) // 2
    return not rows_match or label_only or (bool(facts) and not cited_fact_ids('\n'.join(narrative)))


def analyze(db, request, backend='claude', segment=None, companies=None, writer=None, output_dir=None, lang='es'):
    jid = start(db, 'analysis', request, backend)
    try:
        scope = resolve_scope(db, request, segment, companies)
        log(db, jid, f'scope: {len(scope)} companies')
        facts, pack = evidence_pack(db, scope)
        log(db, jid, f'evidence: {len(facts)} facts')
        prompt = (RULES + '\nDevuelve JSON según el esquema. El alcance exacto son estas empresas: ' +
                  ', '.join(e['name'] for e in scope) + '. Una fila por empresa. 3 a 6 partes, 2 párrafos de apertura.\n\n' + pack)
        def generate(text):
            text = model_language(text, lang)
            if writer:
                return writer(text, ANALYSIS_SCHEMA)
            if backend == 'ollama':
                return structured_local(text, ANALYSIS_SCHEMA)
            return ResearchBackend(backend, timeout=900).run(text, ANALYSIS_SCHEMA, writing=True)
        try:
            data = generate(prompt)
        except (ValueError, RuntimeError) as exc:  # a malformed answer gets one more attempt
            log(db, jid, f'writer retry after: {str(exc)[:120]}')
            data = generate(prompt + '\nResponde únicamente con el objeto JSON del esquema.')
        try:
            data = validate(data)
        except ValueError as exc:
            log(db, jid, f'JSON validation retry: {exc}')
            data = validate(generate(prompt + '\nCorrige el JSON anterior: ' + str(exc) +
                                     '\nRespuesta anterior:\n' + json.dumps(data, ensure_ascii=False)))
        if writer is None and low_quality(data, scope, facts):
            log(db, jid, 'quality retry: prose, citations or grid scope missing')
            compact = '\n'.join(_fact_line(f) for f in facts[:40])
            data = validate(generate(RULES + '\nEscribe un análisis real, no etiquetas sueltas. Empresas exactas: ' +
                                     ', '.join(e['name'] for e in scope) + '\nHechos:\n' + compact))
        used_fallback = writer is None and low_quality(data, scope, facts)
        if used_fallback:
            log(db, jid, 'model returned placeholders; using conservative evidence report')
            data = validate(fallback_analysis(db, scope, facts, request))
        log(db, jid, 'writing complete; checking paragraphs')
        def repair(text, errors, ref=None):
            kind = field_kind(ref)
            repair_prompt = (REPAIR_RULES + '\nTipo de texto: ' + kind + '. Reescribe solo este texto y responde JSON {"text":"..."}. '
                             'Quita o cita cada cifra marcada; no agregues cifras nuevas sin [fID]. '
                             'Errores: ' + json.dumps(errors, ensure_ascii=False) + '\nTexto: ' + text + '\nEvidencia:\n' + pack)
            repair_prompt = model_language(repair_prompt, lang)
            if writer:
                return writer(repair_prompt, {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False})['text']
            if backend == 'ollama':
                return structured_local(repair_prompt, {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}, timeout=300)['text']
            return ResearchBackend(backend, timeout=300).run(repair_prompt, {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}, writing=True)['text']
        archive_class = {norm(g['name']): g['verdict_class'] for g in rows(db,
            "SELECT e.name, g.verdict_class FROM grid g JOIN entities e ON e.id=g.entity_id WHERE g.verdict_class IN ('pass','partial','fail','insufficient')")}
        for row in data['grid_rows']:
            row['verdict_class'] = archive_class.get(norm(row['company']), row['verdict_class'])
        flagged = guard_report(data, facts, scope, None if used_fallback else repair)
        target = Path(output_dir or ROOT / 'reports')
        target.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r'[^a-z0-9_]+', '_', norm(segment or request).replace(' ', '_')).strip('_')[:48] or 'analisis'
        base = target / f'{slug}_{datetime.now().strftime("%Y%m%d_%H%M")}'
        md, cited = base.with_suffix('.md'), base.with_name(base.name + '_cited.md')
        md.write_text(localize_document(render(data, facts, flagged, False), lang))
        cited.write_text(localize_document(render(data, facts, flagged, True), lang))
        raw = base.with_suffix('.json')
        raw.write_text(json.dumps({'output': data, 'guards': flagged, 'scope': [e['name'] for e in scope]}, ensure_ascii=False, indent=2))
        docx = None
        if shutil.which('pandoc'):
            docx = base.with_suffix('.docx')
            cmd = ['pandoc', str(md), '-f', 'markdown-auto_identifiers', '-o', str(docx)]
            reference = load()['report'].get('reference_docx')
            if reference and Path(reference).exists(): cmd += ['--reference-doc', reference]
            subprocess.run(cmd, check=True)
        result = {'job': jid, 'markdown': str(md), 'cited_markdown': str(cited), 'docx': str(docx) if docx else None,
                  'json': str(raw), 'guards': flagged, 'scope': [e['name'] for e in scope], 'fact_ids': [f['id'] for f in facts]}
        log(db, jid, 'export complete')
        finish(db, jid, result)
        return result
    except Exception as exc:
        finish(db, jid, error=exc)
        raise
