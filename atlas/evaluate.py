"""Evidence-bound idea evaluations with conservative fallbacks and exports."""
from .codes import normalize, to_code
import copy
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from .i18n import localize_document, model_language
from .analysis import RULES, guard_text, evidence_pack, resolve_scope, sources
from .config import load
from .context import cited_fact_ids
from .embeddings import rank
from .models import ResearchBackend, structured_local
from .pipeline import start, log, finish
from .radar import entries
from .schemas import EVALUATION_SCHEMA, QUESTION_KEYS, obj
from .store import ROOT, now, norm, rows

TEXT_SCHEMA = obj({'text': {'type': 'string'}})


def validate(data, schema=EVALUATION_SCHEMA):
    data = normalize(data)
    """Validate strict output locally, including enums and nullable method objects."""
    if 'anyOf' in schema:
        for option in schema['anyOf']:
            try:
                validate(data, option)
                return data
            except ValueError:
                pass
        raise ValueError('Invalid nullable value')
    kind = schema['type']
    valid = {'object': isinstance(data, dict), 'array': isinstance(data, list),
             'string': isinstance(data, str), 'integer': type(data) is int, 'null': data is None}[kind]
    if not valid or ('enum' in schema and data not in schema['enum']):
        raise ValueError('Invalid evaluation field')
    if kind == 'object':
        if set(data) != set(schema['required']):
            raise ValueError('Invalid evaluation keys')
        for key, child in schema['properties'].items():
            validate(data[key], child)
    if kind == 'array':
        if not schema.get('minItems', 0) <= len(data) <= schema.get('maxItems', float('inf')):
            raise ValueError('Invalid evaluation list length')
        for value in data:
            validate(value, schema['items'])
    return data


def retrieve(db, idea):
    scope = resolve_scope(db, idea)
    # Naming a supplier must not hide the businesses comparable to the idea: also search without the names.
    unnamed = idea
    for entity in scope:
        unnamed = re.sub(re.escape(entity['name']), ' ', unnamed, flags=re.I)
    if unnamed != idea:
        known = {e['id'] for e in scope}
        scope = scope + [e for e in resolve_scope(db, unnamed) if e['id'] not in known]
    scope = scope[:12]
    facts, pack = evidence_pack(db, scope) if scope else ([], 'No hay empresas comparables con evidencia.')
    radar = rank(db, idea, entries(db), 'radar',
                 lambda e: f"{e['name']} {e['tagline'] or ''} {e['layer']}", 12)
    methods = rows(db, 'SELECT * FROM methods WHERE coalesce(false_method,0)=0 ORDER BY id')
    pack += '\nMétodos disponibles (contexto, no evidencia de resultados):\n' + json.dumps(methods, ensure_ascii=False)
    pack += '\nRadar coincidente (descripciones publicadas, no hechos verificados):\n' + json.dumps(radar, ensure_ascii=False)
    return scope, facts, pack, radar, methods


def fallback_evaluation(idea, scope, facts):
    comparables = []
    for entity in scope:
        visible = [f for f in facts if f['entity_id'] == entity['id']]
        if visible:
            comparables.append({'name': entity['name'], 'why_comparable': 'Coincidencia en la recuperación local; revisar pertinencia.',
                                'what_happened': 'Hay evidencia visible; no se infiere un resultado empresarial.',
                                'lesson': 'Revisar las citas antes de trasladar el caso a esta idea.',
                                'fact_ids': [f['id'] for f in visible]})
    return {'idea_restated': re.sub(r'[\u2013\u2014]', ',', idea), 'questions': {key: {'answer': 'Sin evidencia suficiente para cerrar esta pregunta.',
            'verdict_class': 'insufficient', 'fact_ids': []} for key in QUESTION_KEYS}, 'comparables': comparables,
            'time_method': None, 'kill_criteria': ['El comprador rechaza pagar por resolver el problema.',
                'El comprador resuelve el problema con su sustituto actual sin cambiar su gasto.',
                'El precio aceptado no cubre el costo observado de entregar el servicio.'],
            'cheapest_test': ['Hablar con un comprador que tenga el problema y observar cómo lo resuelve hoy.',
                'Ofrecer una entrega manual acotada con precio y fecha, y pedir un compromiso de pago.',
                'Registrar la respuesta y los costos reales antes de construir.'],
            'crowding': {'layer': 'unclassified', 'count': 0, 'names': []}, 'verdict_class': 'insufficient',
            'verdict': 'Sin base suficiente para defender la idea con la evidencia disponible.',
            'cited_fact_ids': [], 'missing': ['Validar comprador, venta repetida y margen con evidencia directa.']}


def text_fields(data):
    """Yield mutable text locations without treating IDs, enums or names as prose."""
    yield data, 'idea_restated', 'una frase: quién compra qué'
    yield data, 'verdict', 'un párrafo de veredicto'
    for question in data['questions'].values():
        yield question, 'answer', 'una celda de tabla, breve'
    for comparable in data['comparables']:
        for key in ('why_comparable', 'what_happened', 'lesson'):
            yield comparable, key, 'una frase de comparación'
    if data['time_method']:
        yield data['time_method'], 'why', 'una frase sobre el método'
    for key in ('kill_criteria', 'cheapest_test', 'missing'):
        for i in range(len(data[key])):
            yield data[key], i, 'una viñeta concreta'


def guard_evaluation(data, facts, scope, radar_all, methods, repair=None):
    flagged = {}
    for i, (parent, key, kind) in enumerate(text_fields(data)):
        errors = guard_text(parent[key], facts)
        if any(errors.values()) and repair:
            try:
                parent[key] = repair(parent[key], errors, kind)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                errors['repair_failed'] = str(exc)
            else:
                errors = guard_text(parent[key], facts)
        if any(errors.values()):
            flagged[f'paragraph_{i}'] = {'text': parent[key], **errors}
    known = {f['id'] for f in facts}
    by_name = {e['name']: {f['id'] for f in facts if f['entity_id'] == e['id']} for e in scope}
    selected = []
    for item in data['comparables']:
        if item['name'] not in by_name:
            flagged['comparables'] = 'Se descartaron nombres fuera del paquete.'
            continue
        if set(item['fact_ids']) - by_name[item['name']]:
            flagged['comparable_ids_' + item['name']] = 'Se descartaron citas ajenas al comparable.'
        item['fact_ids'] = sorted(set(item['fact_ids']) & by_name[item['name']])
        if not item['fact_ids']:
            flagged['comparable_evidence'] = 'Hay comparables sin hechos visibles propios.'
        selected.append(item)
    data['comparables'] = selected
    for key, question in data['questions'].items():
        unknown = set(question['fact_ids']) - known
        if unknown:
            flagged['question_' + key] = sorted(unknown)
        question['fact_ids'] = sorted(set(question['fact_ids']) & known)
        if not question['fact_ids']:
            question['verdict_class'] = 'insufficient'
    classes = [q['verdict_class'] for q in data['questions'].values()]
    if data['verdict_class'] == 'pass' and ('fail' in classes or classes.count('insufficient') > 1):
        data['verdict_class'] = 'insufficient' if classes.count('insufficient') > 1 else 'partial'
        flagged['verdict_rule'] = 'El veredicto fue limitado por las respuestas de la rejilla.'
    visible_companies = sum(bool(ids) for ids in by_name.values())
    if visible_companies < 3:
        data['verdict_class'] = 'insufficient'
        warning = f'Solo hay {visible_companies} empresas recuperadas con hechos visibles; se requieren al menos 3.'
        data['missing'].append(warning)
        data['verdict'] = warning + ' ' + data['verdict']
        flagged['coverage'] = warning
    if data['time_method'] and data['time_method']['id'] not in {str(m['id']) for m in methods}:
        data['time_method'] = None
        flagged['time_method'] = 'Método fuera de la base descartado.'
    layer = data['crowding']['layer']
    matches = [e for e in radar_all if e['layer'] == layer] if layer != 'unclassified' else []
    data['crowding'] = {'layer': layer, 'count': len(matches), 'names': [e['name'] for e in matches]}
    if set(data['cited_fact_ids']) - known:
        flagged['cited_fact_ids'] = sorted(set(data['cited_fact_ids']) - known)
    used = set(data['cited_fact_ids']) & known
    used |= set().union(*(set(q['fact_ids']) for q in data['questions'].values()))
    used |= set().union(*(set(c['fact_ids']) for c in selected)) if selected else set()
    used |= cited_fact_ids('\n'.join(parent[key] for parent, key, _ in text_fields(data))) & known
    data['cited_fact_ids'] = sorted(used)
    return flagged


QUESTION_LABELS = {'time': 'Plazo', 'repeat_sale': 'Venta repetida', 'substitute': 'Sustituto', 'margin': 'Margen'}


def editorial_notes(flagged):
    """Guard results as readable bullets, for a document a person will open."""
    notes = []
    for key, value in flagged.items():
        if isinstance(value, dict):
            problems = [f'{label}: {", ".join(map(str, value[field]))}' for field, label in
                        (('unsupported_numbers', 'cifras sin respaldo'), ('unsupported_years', 'años sin respaldo'),
                         ('missing_ids', 'referencias inexistentes')) if value.get(field)]
            if value.get('dash'):
                problems.append('contiene guion largo')
            notes.append(f"{value.get('text', key)} ({'; '.join(problems) or 'revisar'})")
        else:
            notes.append(', '.join(map(str, value)) if isinstance(value, list) else str(value))
    return notes


def render(data, facts, flagged, methods=()):
    def refs(ids):
        return ' '.join(f'[f{i}]' for i in ids)
    method = data['time_method']
    method_name = next((m['name'] for m in methods if str(m['id']) == str(method['id'])), '') if method else ''
    lines = [load()['report'].get('author', ''), '', '# Evaluación de idea', '', data['idea_restated'], '',
             'Lectura automática. Las interpretaciones siguientes requieren revisión; las citas se muestran aparte.',
             '', '## Veredicto: ' + data['verdict_class'], '', data['verdict'], '',
             '| Pregunta | Respuesta | Clase | Evidencia |', '|---|---|---|---|']
    for key, q in data['questions'].items():
        lines.append('| ' + ' | '.join(str(x).replace('|', '/') for x in
                     (QUESTION_LABELS[key], q['answer'], q['verdict_class'], refs(q['fact_ids']))) + ' |')
    lines += ['', '## Comparables', '']
    for c in data['comparables']:
        lines += ['### ' + c['name'], '', c['why_comparable'], '', c['what_happened'], '', c['lesson'], refs(c['fact_ids']), '']
    lines += ['## Método para comprar tiempo', '', (f"**{method_name}.** {method['why']}" if method_name else method['why']) if method else 'Sin método sustentado.',
              '', '## Criterios para descartar', ''] + ['- ' + x for x in data['kill_criteria']]
    lines += ['', '## Prueba más barata', ''] + [f'{i}. {x}' for i, x in enumerate(data['cheapest_test'], 1)]
    crowd = data['crowding']
    lines += ['', '## Saturación del radar', '', f"{crowd['layer']}: {crowd['count']} entradas.", ', '.join(crowd['names']),
              '', '## Lo que falta', ''] + ['- ' + x for x in data['missing']]
    lines += ['', '## Citas verificadas', '']
    for f in facts:
        if f['id'] in data['cited_fact_ids']:
            lines += [f"[f{f['id']}] {f.get('name') or ''}", '', '> ' + (f.get('quote') or '').replace('\n', '\n> '),
                      '', f.get('url') or '', '']
    bibliography, caveat = sources(facts, set(data['cited_fact_ids']))
    lines += ['## Fuentes', ''] + ['- ' + x for x in bibliography] + ['', caveat]
    if flagged:
        lines += ['', '## Revisión editorial', ''] + ['- ' + x for x in editorial_notes(flagged)]
    return '\n'.join(lines) + '\n'


def evaluate(db, idea, backend='claude', writer=None, output_dir=None, lang='es'):
    if not idea.strip() or backend not in ('claude', 'codex', 'ollama', 'gemini'):
        raise ValueError('Idea or backend invalid')
    jid = start(db, 'evaluation', idea, backend)
    try:
        scope, facts, pack, radar, methods = retrieve(db, idea)
        log(db, jid, f'scope: {len(scope)} companies')
        log(db, jid, f'evidence: {len(facts)} facts')
        def generate(prompt, schema):
            prompt = model_language(prompt, lang)
            if writer:
                return writer(prompt, schema)
            if backend == 'ollama':
                return structured_local(prompt, schema)
            return ResearchBackend(backend, timeout=900).run(prompt, schema, writing=True)
        prompt = (RULES + '\nEvalúa esta idea: ' + idea + '\nRestituye quién compra qué. Responde las cuatro '
                  'preguntas de plazo, venta repetida, sustituto y margen. Solo comparables del paquete, con sus fact_ids. '
                  'Criterios para descartar: exactamente tres hechos observables futuros, no afirmaciones de resultados. '
                  'Prueba más barata: pasos concretos con un comprador; sin código ni prototipo salvo necesidad explícita. '
                  'time_method: id de methods y por qué podría pagar la espera, o null. '
                  'crowding.layer: capa de lo vendido por la idea; sin_clasificar si no se puede determinar. '
                  'Sin hechos en una pregunta: sin base. No cierres pasa si alguna no pasa o más de una sin base.\n' + pack)
        failure = None
        used_fallback = False
        for attempt in range(2):
            try:
                data = copy.deepcopy(validate(generate(prompt, EVALUATION_SCHEMA)))
                break
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                failure = str(exc)
                log(db, jid, 'writer retry: ' + failure[:150])
                prompt += '\nCorrige el formato: ' + failure[:150]
        else:
            used_fallback = True
            data = fallback_evaluation(idea, scope, facts)
        def repair(text, errors, kind):
            result = generate(RULES + '\nRepara solo este texto, tipo: ' + kind + '. Devuelve {"text":"..."}. '
                              'Errores: ' + json.dumps(errors) + '\nTexto: ' + text + '\n' + pack, TEXT_SCHEMA)
            return validate(result, TEXT_SCHEMA)['text']
        log(db, jid, 'writing complete; checking paragraphs')
        flagged = guard_evaluation(data, facts, scope, entries(db), methods, None if used_fallback else repair)
        if failure:
            flagged['writer'] = 'El redactor falló o requirió reintento: ' + failure
        target = Path(output_dir or ROOT / 'reports')
        target.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r'[^a-z0-9_]+', '_', norm(idea))[:48].strip('_') or 'idea'
        base = target / f'idea_{slug}_{datetime.now():%Y%m%d_%H%M%S_%f}'
        md, raw = base.with_suffix('.md'), base.with_suffix('.json')
        docx = None
        md.write_text(localize_document(render(data, facts, flagged, methods), lang))
        if shutil.which('pandoc'):
            destination = base.with_suffix('.docx')
            command = ['pandoc', str(md), '-f', 'markdown-auto_identifiers', '-o', str(destination)]
            reference = load()['report'].get('reference_docx')
            if reference and Path(reference).exists():
                command += ['--reference-doc', reference]
            try:
                subprocess.run(command, check=True, capture_output=True)
                docx = str(destination)
            except (OSError, subprocess.CalledProcessError) as exc:
                flagged['word_export'] = str(exc)
        else:
            flagged['word_export'] = 'Pandoc no está disponible; se conserva Markdown.'
        md.write_text(localize_document(render(data, facts, flagged, methods), lang))
        payload = {'output': data, 'guards': flagged, 'fact_ids': [f['id'] for f in facts],
                   'scope': [e['name'] for e in scope], 'radar_matches': radar}
        raw.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        eid = db.execute('''INSERT INTO idea_evaluations(idea,created_at,backend,verdict_class,json,md_path,docx_path)
            VALUES(?,?,?,?,?,?,?)''', (idea, now(), backend, data['verdict_class'], json.dumps(payload, ensure_ascii=False), str(md), docx)).lastrowid
        result = {'job': jid, 'evaluation': eid, 'markdown': str(md), 'json': str(raw), 'docx': docx, 'guards': flagged}
        log(db, jid, 'export complete')
        finish(db, jid, result)
        return result
    except Exception as exc:
        finish(db, jid, error=exc)
        raise


def rerender(db, evaluation_id):
    """Rewrite the Markdown and Word files of a stored evaluation without calling a model."""
    row = db.execute('SELECT * FROM idea_evaluations WHERE id=?', (evaluation_id,)).fetchone()
    payload = json.loads(row['json'])
    marks = ','.join('?' * len(payload['fact_ids']))
    facts = rows(db, f"""SELECT f.*, e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id
        WHERE f.id IN ({marks})""", payload['fact_ids'])
    methods = rows(db, 'SELECT * FROM methods')
    md = Path(row['md_path'])
    md.write_text(render(payload['output'], facts, payload['guards'], methods))
    command = ['pandoc', str(md), '-f', 'markdown-auto_identifiers', '-o', row['docx_path']]
    reference = load()['report'].get('reference_docx')
    if reference and Path(reference).exists():
        command += ['--reference-doc', reference]
    subprocess.run(command, check=True, capture_output=True)
    return str(md)
