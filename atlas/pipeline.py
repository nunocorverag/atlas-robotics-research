"""Research jobs, grounded answers, and reports.

Two models, two jobs:
- the advanced backend (Claude Code headless by default, or Codex or Antigravity) searches the web and
  returns facts in the research inbox format, each with URL and verbatim quote;
- the basic model (local Ollama) only ever writes from facts already in the base, citing them, and a
  post-check flags any number in its text that no cited fact supports.
"""
import json
import re
import uuid

from .i18n import english_text, model_language
from .config import load
from .context import FACT_SELECT, cited_fact_ids, conversation_context, job_chain, scoped_facts, segment_for_job
from .models import ResearchBackend, answer, gemini, RUNTIME
from .store import ROOT, VISIBLE, import_batch, norm, now, rows
from .verify import unsupported_numbers, verify

from .schemas import BATCH_SCHEMA, PLAN_SCHEMA
from .embeddings import rank

RULES = (
    'Reglas: cada cifra lleva URL y una cita literal corta, copiada de la página en su idioma original, '
    'que contiene la cifra. Si no encuentras fuente, usa null para escalares desconocidos y listas vacías para colecciones, y anótalo en gaps: un blanco '
    'honesto vale más que una cifra dudosa. No conviertas monedas ni calcules cifras; si una cifra es '
    'derivada, agrega el campo "derivation" explicando de dónde sale. No mezcles capas (registro, '
    'empresa, prensa, analista, operador). Texto libre en español, sin rayas largas ni medias.'
)


def start(db, kind, prompt, backend, parent_job_id=None):
    if parent_job_id:
        parent = job_chain(db, parent_job_id)[-1]
        if parent['status'] != 'done':
            raise ValueError('Only completed jobs can be continued')
    jid = uuid.uuid4().hex[:12]
    from .sharing import OWNER
    db.execute('INSERT INTO jobs(id,kind,prompt,backend,status,started,log,parent_job_id,owner) VALUES(?,?,?,?,?,?,?,?,?)',
               (jid, kind, prompt, backend, 'running', now(), '', parent_job_id, OWNER.get()))
    db.commit()
    return jid


def log(db, jid, line):
    db.execute("UPDATE jobs SET log=COALESCE(log,'')||? WHERE id=?", (f'[{now()}] {line}\n', jid))
    db.commit()


def finish(db, jid, result=None, error=None):
    db.execute('UPDATE jobs SET status=?,finished=?,result_json=? WHERE id=?',
               ('failed' if error else 'done', now(),
                json.dumps(result, ensure_ascii=False) if result is not None else None, jid))
    if error:
        log(db, jid, f'error: {error}')
    db.commit()
    from . import remote
    if remote.enabled():
        path = db.execute('PRAGMA database_list').fetchone()[2]
        remote.save(main_db=path or None)


def relevant(db, question, limit=40):
    """Visible facts and voices ranked by keyword overlap with the question."""
    tokens = {t for t in re.findall(r'\w+', norm(question)) if len(t) > 3 and not t.isdigit()}
    tokens -= {'como', 'cual', 'cuales', 'para', 'sobre', 'panorama', 'analisis', 'dame', 'tiene', 'quien'}

    facts = rows(db, FACT_SELECT)
    return rank(db, question, facts, 'fact', lambda f: ' '.join(str(f.get(k) or '') + ' ' + english_text(f.get(k)) for k in ('name', 'segment', 'entity_segment', 'field', 'claim', 'publisher')), limit)


def _fact_line(f):
    who = f.get('name') or f.get('segment') or ''
    return (f"[f{f['id']}] {who}: {f['field']} = {f['value']} {f.get('unit') or ''}"
            f" ({f.get('layer')}, {f.get('as_of') or 's/f'}); {f.get('claim') or ''}")


def profiles(db, question, limit=12):
    """Qualitative context: who pays, business model and grid answers of the companies the question names."""
    q = norm(question)
    tokens = {t for t in re.findall(r'\w+', q) if len(t) > 3}
    found = []
    candidates = rows(db, "SELECT e.*,g.q1_time,g.q2_repeat_sale,g.q3_substitute,g.q4_margin,g.verdict,g.verdict_class FROM entities e "
                      "LEFT JOIN grid g ON g.entity_id=e.id AND g.review!='rejected' WHERE e.segment IS NOT NULL")
    for e in rank(db, question, candidates, 'entity', lambda e: ' '.join(str(e.get(k) or '') + ' ' + english_text(e.get(k)) for k in ('name', 'segment', 'country', 'who_pays', 'business_model')), limit=limit):
        names = [e['name'], *json.loads(e['aliases'] or '[]')]
        if any(norm(n).split(' (')[0] in q for n in names):
            found.insert(0, e)  # named explicitly: first
        elif (e['segment'] and norm(e['segment']) in q) or (e['country'] and norm(e['country']) in q):
            found.append(e)
        elif len(found) < limit // 2:
            found.append(e)  # best keyword matches on who pays and business model, for questions that name no company
    # companies from the named country first, then the rest of the segment
    found.sort(key=lambda e: 0 if any(norm(n).split(' (')[0] in q for n in [e['name']]) else
               1 if e['country'] and norm(e['country']) in q else 2)
    lines = []
    for e in found[:limit]:
        parts = [f"quién paga: {e['who_pays']}" if e['who_pays'] else '', f"modelo: {e['business_model']}" if e['business_model'] else '',
                 f"plazo: {e['q1_time']}" if e['q1_time'] else '', f"venta repetida: {e['q2_repeat_sale']}" if e['q2_repeat_sale'] else '',
                 f"sustituto: {e['q3_substitute']}" if e['q3_substitute'] else '', f"margen: {e['q4_margin']}" if e['q4_margin'] else '', f"veredicto: {e['verdict']}" if e['verdict'] else '']
        lines.append(f"[e{e['id']}] {e['name']} ({e['segment']}, {e['outcome'] or 's/r'}): " + '; '.join(p for p in parts if p))
    return lines


def grounded(db, question, model=answer, parent_job_id=None, lang='es'):
    facts = scoped_facts(db, job_id=parent_job_id) if parent_job_id else relevant(db, question)
    facts = facts[-80:]
    history = conversation_context(db, parent_job_id) if parent_job_id else ''
    context = '\n'.join(_fact_line(f) for f in facts)
    if not parent_job_id:
        context = 'Perfiles (análisis cualitativo, sin cifras verificables; cítalos como [eID]):\n' + '\n'.join(profiles(db, question)) + '\n\nCifras verificadas:\n' + context
    prompt = (
        'Eres el asistente de un atlas de empresas de robótica. Responde en español, breve y concreto, '
        'usando solamente los hechos de abajo. Cita cada cifra con su identificador, por ejemplo [f12], y los perfiles con [e3]. Las cifras solo pueden salir de las líneas [f]. '
        'Si la base no tiene el dato, dilo con la frase "no hay dato en la base". No inventes cifras ni '
        'hagas cuentas que no estén en los hechos. No uses rayas largas.\n\n'
        f'Conversación previa (no es evidencia):\n{history}\n\nPregunta: {question}\n\nHechos:\n{context}'
    )
    result = model(model_language(prompt, lang))
    bad = unsupported_numbers(result, facts)
    return {'answer': result, 'unsupported_numbers': bad, 'facts': facts,
            'unsupported_citations': sorted(cited_fact_ids(result) - {f['id'] for f in facts})}


def ask(db, question, deep=False, backend=None, model=answer, parent_job_id=None, lang='es'):
    if backend == 'gemini':
        model = gemini
    selected = 'gemini' if backend == 'gemini' else (RUNTIME.get() or {}).get('default', 'ollama')
    jid = start(db, 'ask', question, selected, parent_job_id)
    try:
        result = grounded(db, question, model, parent_job_id, lang)
        result['job'] = jid
        for f in result['facts']:
            db.execute('INSERT OR IGNORE INTO job_facts VALUES(?,?)', (jid, f['id']))
        if deep and (not result['facts'] or any(p in result['answer'].casefold() for p in ('no hay dato en la base', 'no data in the database'))):
            result['research_job'] = research(db, question, None if backend == 'gemini' else backend, max_entities=1, model=model)
        finish(db, jid, {k: v for k, v in result.items() if k != 'facts'})
        return result
    except Exception as exc:
        finish(db, jid, error=exc)
        raise


def research(db, prompt, backend=None, max_entities=None, model=answer, backend_obj=None, parent_job_id=None, on_start=None):
    cfg = load()
    backend = backend or cfg['models']['advanced']
    max_entities = max_entities or cfg['research']['max_entities']
    jid = start(db, 'research', prompt, backend, parent_job_id)
    advanced = backend_obj or ResearchBackend(backend, timeout=cfg['research']['timeout_seconds'],
                                              models=cfg['models'])
    schema_text = (ROOT / 'research_inbox/SCHEMA.md').read_text()
    try:
        if on_start:
            on_start(jid)
        history = conversation_context(db, parent_job_id) if parent_job_id else ''
        request = prompt + ('\nContinuación del trabajo anterior:\n' + history if history else '')
        existing = [x['name'] for x in rows(db, "SELECT name FROM entities WHERE segment IS NOT NULL AND segment!=''")]
        log(db, jid, f'planning with {backend}')
        plan = advanced.run(
            f'Vas a planear una investigación para un atlas de empresas de robótica. Pedido: "{request}".\n'
            f'Empresas que ya están en la base: {json.dumps(existing, ensure_ascii=False)}.\n'
            'Devuelve el segmento (uno de estos valores: vision computacional, cuadrupedos, humanoides, inspeccion y campo, componentes, software para robots, defensa, '
            'conduccion autonoma, sensores y lidar, brazos colaborativos, robotica de consumo, logistica y '
            f'almacen, herramientas para robotica, protesis roboticas), hasta {max_entities} empresas a '
            'investigar y las preguntas clave. Las empresas deben corresponder exactamente al pedido, '
            'respetando su alcance (país, región, segmento, tipo de cliente). Haz una búsqueda web rápida '
            'para identificarlas si no las conoces. Prefiere empresas que no están en la base; repite una '
            'que ya está solo si el pedido la nombra o si es indispensable. Si el pedido trata de una o '
            'varias personas (fundadores, investigadores, inversionistas), las entidades son esas personas '
            'por su nombre, no la institución donde trabajan.', PLAN_SCHEMA)
        log(db, jid, f"plan: {plan.get('segment')} -> {plan.get('entities')}")
        merged = {'batch': jid, 'prompt': prompt, 'segment_label': plan.get('segment'), 'summary': '', 'companies': [], 'people': [],
                  'segment_facts': [], 'voices': [], 'gaps': []}
        completed = 0
        failures = []
        if not plan.get('entities'):
            raise ValueError('El plan no identificó empresas para investigar.')
        for name in plan['entities'][:max_entities]:
            log(db, jid, f'researching {name}')
            try:
                batch = advanced.run(
                    f'Investiga únicamente a "{name}" para este pedido: "{request}". '
                    'Si es una empresa, devuélvela sola en companies. Si es una persona, devuélvela en people '
                    '(role, affiliation, bio, influence y relaciones con tipo y target_kind) y pon en companies '
                    'las empresas que fundó o dirige, con sus cifras. Lo demás sirve solo como contexto. Preguntas: '
                    f"{json.dumps(plan.get('questions', []), ensure_ascii=False)}.\n"
                    'La pregunta central del atlas es quién paga y quién espera: cuánto plazo exige la unidad '
                    'antes de dejar de exigirlo, si la venta que lo cierra se repite, contra qué sustituto '
                    'compite y si el margen de cada venta repetida paga la estructura. '
                    f'{RULES}\nDevuelve JSON con este formato exacto:\n{schema_text}', BATCH_SCHEMA)
            except Exception as exc:  # one failed company does not sink the job
                log(db, jid, f'failed {name}: {exc}')
                failures.append(name)
                merged['gaps'].append(f'No se pudo investigar {name}: {exc}')
                continue
            completed += 1
            for key in ('companies', 'people', 'segment_facts', 'voices', 'gaps'):
                merged[key].extend(batch.get(key) or [])
            if batch.get('summary'):
                merged['summary'] = (merged['summary'] + ' ' + batch['summary']).strip()
        path = ROOT / 'research_inbox/jobs' / f'{jid}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x') as file:
            json.dump({'parent_job_id': parent_job_id, 'plan': plan, **merged}, file, ensure_ascii=False, indent=2)
        if not completed:
            raise RuntimeError('Fallaron todas las empresas investigadas. Consulta el registro del trabajo.')
        import_batch(db, merged, jid)
        log(db, jid, f"imported {len(merged['companies'])} companies; verifying sources")
        verify(db, pending=True, job_id=jid)
        counts = dict(db.execute(
            'SELECT verification,COUNT(*) FROM facts WHERE id IN (SELECT fact_id FROM job_facts WHERE job_id=?) GROUP BY verification', (jid,)).fetchall())
        log(db, jid, f'verification: {counts}')
        summary = synthesize(db, plan.get('segment') or prompt, model, job_id=jid, question=prompt)
        output = {'job': jid, 'plan': plan, 'failed_entities': failures, 'completed_entities': completed, 'verification': counts, **summary}
        finish(db, jid, output)
        return output
    except Exception as exc:
        finish(db, jid, error=exc)
        raise


def synthesize(db, segment, model=answer, job_id=None, question=None, summary_source='model', lang='es'):
    """Summarize an exact scope. A job summary never overwrites the segment overview."""
    facts = scoped_facts(db, segment=segment, job_id=job_id)[-80:]
    context = '\n'.join(_fact_line(f) + f"; cita original: {f.get('quote') or 'sin cita'}" for f in facts)
    text = model(model_language(
        f'Escribe una síntesis en español del segmento "{segment}". Pregunta: {question or segment}. '
        'Extensión orientativa: 250 a 400 palabras, menos si la evidencia es escasa. '
        'Usa cuatro apartados Markdown: Qué muestra la evidencia; Quién paga y cómo se repite la venta; '
        'Plazo y sustitutos; Lo que falta saber. No completes apartados con suposiciones. '
        'Limítate a las empresas y hechos que siguen. Cita cada afirmación factual con [fID]. '
        'No presentes métricas de un caso como garantías para toda la empresa o el sector. '
        'Nombra la empresa y el caso concreto al dar métricas. Conserva exactamente comparadores como '
        'hasta, más de o entre; no cambies un valor exacto por un límite. No describas mejoras del sector '
        'ni tendencias temporales a partir de casos aislados. La fecha de la pregunta no es la fecha de los datos. '
        'No infieras compradores, renovación de contratos, ventas recurrentes o rentabilidad de una lista de '
        'capacidades o de una ronda de inversión. Si esos datos faltan, dilo. '
        'Distingue publicidad del proveedor de evidencia independiente. No inventes cifras ni hagas cuentas. '
        f'Sin rayas largas.\n\n{context}', lang)) if facts else ('There is not enough verified evidence to summarize this scope.' if lang == 'en' else 'No hay evidencia verificada suficiente para resumir este alcance.')
    bad = unsupported_numbers(text, facts)
    unknown = sorted(cited_fact_ids(text) - {f['id'] for f in facts})
    missing_citations = bool(facts and not cited_fact_ids(text))
    result = {'summary': text, 'missing_citations': missing_citations, 'unsupported_numbers': bad, 'unsupported_citations': unknown,
              'fact_ids': [f['id'] for f in facts], 'summary_version': 2, 'generated_at': now(),
              'scope': {'segment': segment, 'job_id': job_id}, 'has_evidence': bool(facts),
              'summary_source': summary_source}
    db.execute('INSERT INTO summary_versions(job_id,segment,result_json,created_at) VALUES(?,?,?,?)',
               (job_id, segment, json.dumps(result, ensure_ascii=False), now()))
    if not job_id and facts and not bad and not unknown and not missing_citations:
        db.execute('INSERT OR REPLACE INTO segment_summaries VALUES(?,?,?)', (segment, text, 'synthesis'))
    db.commit()
    return result


def refresh_job_summary(db, job_id, model=answer, summary_source='model', lang='es'):
    job = job_chain(db, job_id)[-1]
    if job['kind'] != 'research' or job['status'] != 'done':
        raise ValueError('Only completed research can be summarized')
    old = json.loads(job['result_json'] or '{}')
    result = synthesize(db, segment_for_job(db, job_id) or job['prompt'], model,
                        job_id=job_id, question=job['prompt'], summary_source=summary_source, lang=lang)
    db.execute('INSERT INTO summary_versions(job_id,segment,result_json,created_at) VALUES(?,?,?,?)',
               (job_id, result['scope']['segment'], job['result_json'], now()))
    if result['unsupported_numbers'] or result['unsupported_citations'] or result['missing_citations'] or not result['has_evidence']:
        result['preserved_previous'] = True
        log(db, job_id, 'new summary needs review; previous reading preserved in job')
        return result
    db.execute('UPDATE jobs SET result_json=? WHERE id=?',
               (json.dumps({**old, **result}, ensure_ascii=False), job_id))
    log(db, job_id, 'summary refreshed from scoped evidence')
    return result


def report(db, segment, lang='es'):
    en = lang == 'en'
    tx = (lambda s: english_text(s) or s) if en else (lambda s: s)
    entities = rows(db, 'SELECT e.*,g.q1_time,g.q2_repeat_sale,g.q3_substitute,g.q4_margin,g.verdict,g.verdict_class FROM entities e '
                        "LEFT JOIN grid g ON g.entity_id=e.id AND g.review!='rejected' WHERE e.segment=? ORDER BY e.name", (segment,))
    summaries = rows(db, "SELECT summary FROM segment_summaries WHERE segment=? AND origin='synthesis'", (segment,))
    visible_ids = {f['id'] for f in rows(db, f'SELECT id FROM facts WHERE {VISIBLE}')}
    summaries = [s for s in summaries if cited_fact_ids(s['summary']) <= visible_ids]
    lines = [f'# {segment}', ''] + [tx(s['summary']) + '\n' for s in summaries] + [
        '| Company | Time | Repeated sale | Substitute | Margin | Verdict | Class |' if en else
        '| Empresa | Plazo | Venta repetida | Sustituto | Margen | Veredicto | Clase |', '|---|---|---|---|---|---|---|']
    for e in entities:
        lines.append('| ' + ' | '.join(str(tx(e[k]) if e[k] else 'no_data').replace('|', '/')
                                       for k in ('name', 'q1_time', 'q2_repeat_sale', 'q3_substitute', 'q4_margin', 'verdict', 'verdict_class')) + ' |')
    lines += ['', '## Figures and sources' if en else '## Cifras y fuentes', '']
    for f in rows(db, 'SELECT f.*,e.name FROM facts f LEFT JOIN entities e ON e.id=f.entity_id '
                      f'WHERE (e.segment=? OR f.segment=?) AND f.{VISIBLE.replace(" review", " f.review")} ORDER BY e.name',
                  (segment, segment)):
        lines.append(f"- {f['name'] or segment}: {f['field']} = {f['value']} {f['unit'] or ''} ({f['layer']}). "
                     f"[f{f['id']}] {f['url'] or ('internal source' if en else 'fuente interna')} ({f['verification']})")
    lines += ['', '## Voices' if en else '## Voces', '']
    for v in rows(db, 'SELECT v.*,e.name FROM voices v LEFT JOIN entities e ON e.id=v.entity_id '
                      f"WHERE (e.segment=? OR v.segment=?) AND v.{VISIBLE.replace(' review', ' v.review')}", (segment, segment)):
        lines.append(f"- {v['name'] or v['publisher']} ({v['layer']}, {v['verification']}): {tx(v['claim'])} {v['url'] or ''}")
    lines += ['', '## What was not found' if en else '## Lo que no se encontró', '']
    for g in rows(db, 'SELECT text FROM gaps WHERE segment=?', (segment,)):
        lines.append('- ' + tx(g['text']))
    return '\n'.join(lines) + '\n'
