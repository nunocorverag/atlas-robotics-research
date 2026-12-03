"""Optional durable copy of user-generated rows in a Turso (libSQL) database.

Streamlit Cloud can wipe local files on restart. When TURSO_DATABASE_URL and
TURSO_AUTH_TOKEN are set, rows that visitors create (jobs, analyses, idea
evaluations, quota counters) are copied to Turso after each change and restored
into the local SQLite files at startup. Without those settings nothing changes.
The research base itself is never copied: it always comes from the public snapshot.
Only the Python standard library is used (Turso's HTTP API).
"""
from .codes import normalize, to_code
import json
import os
import sqlite3
import sys
import threading
import urllib.request
from pathlib import Path

from .store import ROOT

# table -> primary key columns
MAIN_TABLES = {
    'jobs': ('id',),
    'job_facts': ('job_id', 'fact_id'),
    'summary_versions': ('id',),
    'idea_evaluations': ('id',),
}
# only results someone chose to keep leave the machine
SHARED_ONLY = {
    'jobs': 'SELECT * FROM jobs WHERE shared=1',
    'job_facts': 'SELECT * FROM job_facts WHERE job_id IN (SELECT id FROM jobs WHERE shared=1)',
    'summary_versions': 'SELECT * FROM summary_versions WHERE job_id IN (SELECT id FROM jobs WHERE shared=1)',
    'idea_evaluations': 'SELECT * FROM idea_evaluations WHERE shared=1',
}
USAGE_TABLES = {
    'model_usage': ('code_hash', 'utc_day'),
    'failed_codes': ('utc_day',),
}
USAGE_DB = ROOT / 'data/model_usage.db'
REMOTE_SCHEMA = ('CREATE TABLE IF NOT EXISTS atlas_rows '
                 '(tbl TEXT NOT NULL, pk TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(tbl, pk))')
_lock = threading.Lock()
_restored = False
# tests replace this with a local stand-in
_send = None


def settings():
    url = os.environ.get('TURSO_DATABASE_URL', '').strip()
    token = os.environ.get('TURSO_AUTH_TOKEN', '').strip()
    if not url or not token:
        return None
    if url.startswith('libsql://'):
        url = 'https://' + url[len('libsql://'):]
    return url.rstrip('/'), token


def enabled():
    if _send is not None:
        return True
    if os.environ.get('ATLAS_REMOTE_OFF'):  # set by the test runners
        return False
    return settings() is not None


def _arg(value):
    if value is None:
        return {'type': 'null'}
    return {'type': 'text', 'value': str(value)}


def _http(statements):
    url, token = settings()
    body = {'requests': [{'type': 'execute', 'stmt': {'sql': sql, 'args': [_arg(a) for a in args]}}
                         for sql, args in statements] + [{'type': 'close'}]}
    request = urllib.request.Request(url + '/v2/pipeline', data=json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer ' + token,
                                              'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read())
    results = []
    for item in payload.get('results', []):
        if item.get('type') == 'error':
            raise RuntimeError(item.get('error', {}).get('message', 'Turso error'))
        result = (item.get('response') or {}).get('result')
        if result is not None:
            cols = [c.get('name') for c in result.get('cols', [])]
            rows = [[cell.get('value') for cell in row] for row in result.get('rows', [])]
            results.append([dict(zip(cols, row)) for row in rows])
    return results


def _execute(statements):
    return (_send or _http)(statements)


def _rows(db, table, keys):
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute(SHARED_ONLY.get(table, f'SELECT * FROM {table}')).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for row in rows:
        data = dict(row)
        data.pop('owner', None)  # the session token stays on the machine
        pk = json.dumps([data[k] for k in keys], ensure_ascii=False)
        if table == 'jobs' and data.get('result_json'):
            try:
                result = json.loads(data['result_json'])
            except ValueError:
                result = {}
            files = {}
            for key in ('markdown', 'cited_markdown', 'json'):
                name = result.get(key) if isinstance(result, dict) else None
                if isinstance(name, str) and Path(name).is_file():
                    files[name] = Path(name).read_text(encoding='utf-8')
            if files:
                data['_files'] = files
        if table == 'idea_evaluations' and data.get('md_path'):
            md = Path(data['md_path'])
            if md.exists():
                data['_markdown'] = md.read_text(encoding='utf-8')
        out.append((table, pk, json.dumps(data, ensure_ascii=False)))
    return out


def _push(path, tables):
    if not Path(path).exists():
        return
    db = sqlite3.connect(path, timeout=10)
    try:
        rows = [r for table, keys in tables.items() for r in _rows(db, table, keys)]
    finally:
        db.close()
    statements = [(REMOTE_SCHEMA, [])]
    statements += [('INSERT INTO atlas_rows(tbl, pk, data) VALUES (?, ?, ?) '
                    'ON CONFLICT(tbl, pk) DO UPDATE SET data = excluded.data', list(r)) for r in rows]
    for start in range(0, len(statements), 200):
        _execute(statements[start:start + 200])


def save(main_db=None, usage_db=None, wait=False):
    """Copy user-generated rows to Turso. Runs in the background unless wait is true."""
    if not enabled():
        return

    def run():
        with _lock:
            try:
                _push(main_db or ROOT / 'data/atlas.db', MAIN_TABLES)
                _push(usage_db or USAGE_DB, USAGE_TABLES)
            except Exception as exc:  # a failed copy must never break the app
                print(f'atlas.remote: save failed: {exc}', file=sys.stderr)

    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True).start()


def forget(job_id, evaluation=None):
    """Remove a discarded result from the durable store, if it was ever copied."""
    if not enabled():
        return
    statements = [(REMOTE_SCHEMA, []),
                  ("DELETE FROM atlas_rows WHERE tbl='jobs' AND pk=?", [json.dumps([job_id])]),
                  ("DELETE FROM atlas_rows WHERE tbl IN ('job_facts','summary_versions') AND json_extract(data,'$.job_id')=?", [job_id])]
    if evaluation is not None:
        statements.append(("DELETE FROM atlas_rows WHERE tbl='idea_evaluations' AND pk=?", [json.dumps([evaluation])]))
    try:
        with _lock:
            _execute(statements)
    except Exception as exc:
        print(f'atlas.remote: forget failed: {exc}', file=sys.stderr)


def _insert(db, table, data):
    columns = [r[1] for r in db.execute(f'PRAGMA table_info({table})')]
    values = {k: v for k, v in data.items() if k in columns}
    if not values:
        return
    names = ', '.join(values)
    marks = ', '.join('?' for _ in values)
    db.execute(f'INSERT OR REPLACE INTO {table} ({names}) VALUES ({marks})', list(values.values()))


def restore(main_db=None, usage_db=None, force=False):
    """Load saved rows into the local databases once per process. Returns rows restored."""
    global _restored
    if not enabled() or (_restored and not force):
        return 0
    _restored = True
    try:
        result = _execute([(REMOTE_SCHEMA, []), ('SELECT tbl, data FROM atlas_rows', [])])
    except Exception as exc:
        print(f'atlas.remote: restore failed: {exc}', file=sys.stderr)
        return 0
    rows = result[-1] if result else []
    count = 0
    main = sqlite3.connect(main_db or ROOT / 'data/atlas.db', timeout=10)
    usage_path = Path(usage_db or USAGE_DB)
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    usage = sqlite3.connect(usage_path, timeout=10)
    usage.execute('CREATE TABLE IF NOT EXISTS model_usage (code_hash TEXT, utc_day TEXT, calls INTEGER NOT NULL, '
                  'PRIMARY KEY(code_hash, utc_day))')
    usage.execute('CREATE TABLE IF NOT EXISTS failed_codes (utc_day TEXT PRIMARY KEY, failures INTEGER NOT NULL)')
    try:
        for row in rows:
            table, data = row['tbl'], json.loads(row['data'])
            data = normalize(data, table)
            if table in MAIN_TABLES:
                if table == 'jobs' and data.get('status') == 'running':
                    data['status'] = 'failed'  # its worker died with the previous process
                for name, text in (data.pop('_files', None) or {}).items():
                    target = Path(name)
                    if not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(text, encoding='utf-8')
                markdown = data.pop('_markdown', None)
                if markdown and data.get('md_path'):
                    md = Path(data['md_path'])
                    if not md.exists():
                        md.parent.mkdir(parents=True, exist_ok=True)
                        md.write_text(markdown, encoding='utf-8')
                _insert(main, table, data)
            elif table in USAGE_TABLES:
                _insert(usage, table, data)
            else:
                continue
            count += 1
        main.commit()
        usage.commit()
    finally:
        main.close()
        usage.close()
    return count
