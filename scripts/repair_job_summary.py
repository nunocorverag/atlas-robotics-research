"""Back up the database, repair an old job's scope, and regenerate its summaries."""
import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas.context import segment_for_job
from atlas.pipeline import refresh_job_summary, synthesize
from atlas.models import answer
from atlas.store import DB, ROOT, connect, find_entity, norm


def prepare(job_id):
    backup = ROOT / 'data/backups' / f'atlas_{datetime.now():%Y%m%d_%H%M%S_%f}.db'
    backup.parent.mkdir(exist_ok=True)
    with sqlite3.connect(DB) as source, sqlite3.connect(backup) as target:
        source.backup(target)
    print('Backup:', backup, flush=True)
    with connect() as db:
        job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not job:
            raise ValueError('Unknown job')
        path = ROOT / 'research_inbox/jobs' / f'{job_id}.json'
        batch = json.loads(path.read_text()) if path.exists() else {}
        vision = 'vision computacional' in norm(job['prompt'])
        for company in batch.get('companies', []):
            eid = find_entity(db, company['name'])
            if eid is None:
                continue
            if vision:
                db.execute("UPDATE entities SET segment='vision computacional' WHERE id=? AND segment='software para robots'", (eid,))
            for fact in company.get('facts', []):
                row = db.execute('SELECT id FROM facts WHERE entity_id=? AND field=? AND value=? AND url IS ?',
                                 (eid, fact['field'], str(fact['value']), fact.get('url'))).fetchone()
                if row:
                    db.execute('INSERT OR IGNORE INTO job_facts VALUES(?,?)', (job_id, row['id']))
        if vision:
            for table in ('facts', 'voices', 'gaps', 'segment_summaries'):
                db.execute(f"UPDATE {table} SET segment='vision computacional' WHERE origin=? AND segment='software para robots'", (job_id,))
        db.commit()
        print('Scope:', segment_for_job(db, job_id), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job_id')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--summary-file', type=Path, help='Use an editorially reviewed summary instead of generating one')
    args = parser.parse_args()
    prepare(args.job_id)
    if not args.prepare_only:
        model = answer
        source = 'model'
        if args.summary_file:
            reviewed = args.summary_file.read_text()
            model = lambda prompt: reviewed
            source = 'editorial'
        with connect() as db:
            print(json.dumps(refresh_job_summary(db, args.job_id, model, summary_source=source), ensure_ascii=False), flush=True)
            print(json.dumps(synthesize(db, segment_for_job(db, args.job_id), model, summary_source=source), ensure_ascii=False), flush=True)
