"""Keep or discard a finished result.

A finished job (and the idea evaluation it produced) stays only in the local database
until someone chooses. Keep marks it shared, and atlas.remote copies shared rows to the
durable store so everyone sees them after a restart. Discard deletes it. Results nobody
decided on disappear when the hosting platform wipes local files.
"""
import json
from contextvars import ContextVar

from . import remote

# results a visitor can keep or discard; research jobs feed the evidence base and are left alone
DECIDABLE = ('evaluation', 'analysis', 'ask')
# random token of the browser session that launched a job; never a person's identity
OWNER = ContextVar('atlas_owner', default=None)


def evaluation_id(job):
    try:
        return json.loads(job['result_json'] or '{}').get('evaluation')
    except (TypeError, ValueError, AttributeError):
        return None


def job_for_evaluation(db, evaluation):
    for row in db.execute("SELECT * FROM jobs WHERE kind='evaluation' AND result_json IS NOT NULL"):
        if evaluation_id(dict(row)) == evaluation:
            return dict(row)
    return None


def can_decide(job, owner, local):
    """Only the session that launched a job decides on it; locally the owner of the machine decides."""
    if not job or job['status'] != 'done' or job.get('shared') or job['kind'] not in DECIDABLE:
        return False
    return local or (owner is not None and job.get('owner') == owner)


def keep(db, job_id):
    job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not job:
        return False
    db.execute('UPDATE jobs SET shared=1 WHERE id=?', (job_id,))
    evaluation = evaluation_id(dict(job))
    if evaluation:
        db.execute('UPDATE idea_evaluations SET shared=1 WHERE id=?', (evaluation,))
    db.commit()
    path = db.execute('PRAGMA database_list').fetchone()[2]
    remote.save(main_db=path or None)
    return True


def discard(db, job_id):
    job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not job:
        return False
    evaluation = evaluation_id(dict(job))
    if evaluation:
        db.execute('DELETE FROM idea_evaluations WHERE id=?', (evaluation,))
    db.execute('DELETE FROM job_facts WHERE job_id=?', (job_id,))
    db.execute('DELETE FROM summary_versions WHERE job_id=?', (job_id,))
    db.execute('UPDATE jobs SET parent_job_id=NULL WHERE parent_job_id=?', (job_id,))
    db.execute('DELETE FROM jobs WHERE id=?', (job_id,))
    db.commit()
    remote.forget(job_id, evaluation)
    return True
