"""Explicit evidence scopes and persistent research lineage."""
import json
import re

from .store import VISIBLE, rows

FACT_SELECT = ('SELECT f.*,e.name,e.segment AS entity_segment FROM facts f '
               'LEFT JOIN entities e ON e.id=f.entity_id WHERE '
               + VISIBLE.replace('verification', 'f.verification').replace('review', 'f.review'))


def job_chain(db, job_id):
    chain, seen = [], set()
    while job_id:
        if job_id in seen:
            raise ValueError('Circular job history')
        seen.add(job_id)
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('Unknown job')
        chain.append(dict(row))
        job_id = row['parent_job_id']
    return list(reversed(chain))


def scoped_facts(db, segment=None, job_id=None):
    if job_id:
        chain = job_chain(db, job_id)
        ids = [j['id'] for j in chain]
        marks = ','.join('?' for _ in ids)
        # origin supports historical jobs; job_facts also captures reused evidence.
        return rows(db, FACT_SELECT + f' AND (f.origin IN ({marks}) OR f.id IN '
                    f'(SELECT fact_id FROM job_facts WHERE job_id IN ({marks}))) ORDER BY f.id', ids + ids)
    if segment:
        return rows(db, FACT_SELECT + ' AND COALESCE(e.segment,f.segment)=? ORDER BY f.id', (segment,))
    return []


def conversation_context(db, job_id):
    lines = []
    visible_ids = {f['id'] for f in rows(db, FACT_SELECT)}
    for job in job_chain(db, job_id):
        result = json.loads(job['result_json'] or '{}')
        lines.append('Pregunta anterior: ' + job['prompt'])
        text = result.get('answer') or result.get('summary')
        current = job['kind'] != 'research' or result.get('summary_version', 0) >= 2
        if text and cited_fact_ids(text) <= visible_ids and current and not result.get('unsupported_numbers') and not result.get('unsupported_citations') and not result.get('missing_citations'):
            lines.append('Respuesta anterior (contexto, no evidencia): ' + text)
        if result.get('plan'):
            lines.append('Alcance anterior: ' + json.dumps(result['plan'], ensure_ascii=False))
    return '\n'.join(lines)[-16000:]


def cited_fact_ids(text):
    groups = re.findall(r'\[(?:[fe]\d+)(?:\s*[,;]\s*[fe]\d+)*\]', text)
    return {int(fid) for group in groups for fid in re.findall(r'f(\d+)', group)}


def segment_for_job(db, job_id):
    facts = scoped_facts(db, job_id=job_id)
    segments = {f['entity_segment'] or f['segment'] for f in facts} - {None}
    if len(segments) == 1:
        return segments.pop()
    for job in reversed(job_chain(db, job_id)):
        plan = json.loads(job['result_json'] or '{}').get('plan') or {}
        if plan.get('segment'):
            return plan['segment']
    return None
