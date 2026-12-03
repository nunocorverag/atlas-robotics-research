"""Restore and count the public snapshot without models or network access."""
from .codes import normalize, to_code
import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from .store import DB, ROOT, VISIBLE, connect

TABLES = (
    'entities', 'facts', 'grid', 'methods', 'entity_methods', 'relations',
    'products', 'voices', 'gaps', 'cohorts', 'radar_entries',
)
SNAPSHOT = ROOT / 'data/atlas_export.json'


def restore(snapshot, destination):
    """Build a new database, preserving IDs and refusing to overwrite any file."""
    destination = Path(destination)
    data = json.loads(Path(snapshot).read_text(encoding='utf-8'))
    if set(data) != set(TABLES) | {'_meta'}:
        raise ValueError('Unexpected public snapshot tables')
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also protects an existing database from accidental replacement.
    with destination.open('xb'):
        pass
    db = None
    try:
        db = connect(destination)
        with db:
            for table in TABLES:
                columns = [r['name'] for r in db.execute(f'PRAGMA table_info({table})')]
                for record in data[table]:
                    record = normalize(record, table)
                    if not set(record) <= set(columns):
                        raise ValueError(f'Unexpected columns in {table}')
                    names = list(record)
                    quoted = ','.join(f'"{name}"' for name in names)
                    placeholders = ','.join('?' for _ in names)
                    db.execute(f'INSERT INTO {table} ({quoted}) VALUES ({placeholders})',
                               [record[name] for name in names])
            if db.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('Snapshot contains broken references')
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Database integrity check failed')
    except BaseException:
        if db is not None:
            db.close()
        destination.unlink(missing_ok=True)
        raise
    else:
        db.close()
    return data['_meta']


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _managed(destination):
    """True where the database only ever comes from the snapshot: Streamlit Community Cloud
    (the app is mounted under /mount/src) or ATLAS_MANAGED_DB=1. Databases created there
    before the marker existed are refreshed once; a local database is never touched."""
    return os.environ.get('ATLAS_MANAGED_DB') == '1' or str(Path(destination).resolve()).startswith('/mount/src/')


def bootstrap(destination=DB, snapshot=SNAPSHOT):
    """Restore at startup, serializing concurrent Streamlit sessions.

    A database built here gets a marker with the snapshot digest. When the snapshot
    changes (a new deploy), such a database is rebuilt; a database without the
    marker was built by hand and is never replaced.
    """
    import fcntl

    destination = Path(destination)
    marker = destination.with_name(destination.name + '-snapshot')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (destination.parent / '.bootstrap.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not Path(snapshot).exists():
            return False
        digest = _digest(snapshot)
        if destination.exists():
            if not (marker.exists() or _managed(destination)):
                return False
            if marker.exists() and marker.read_text().strip() == digest:
                return False
            fresh = destination.with_name(destination.name + '-new')
            fresh.unlink(missing_ok=True)
            try:
                restore(snapshot, fresh)
            except Exception as error:  # keep serving the old database rather than failing startup
                fresh.unlink(missing_ok=True)
                print(f'atlas: snapshot rebuild failed, keeping the current database: {error}')
                return False
            os.replace(fresh, destination)
        else:
            restore(snapshot, destination)
        marker.write_text(digest)
        return True


def headline(db, metadata):
    """Count stored research labels, without reclassifying or refetching evidence."""
    count = lambda sql: db.execute(sql).fetchone()[0]
    scoped = "kind='company' AND segment IS NOT NULL AND segment!=''"
    companies = count("SELECT COUNT(*) FROM entities WHERE kind='company'")
    lines = [
        f"Snapshot date: {metadata['snapshot_date']}",
        f"Latest entity update (UTC): {metadata['latest_entity_update']}",
        f"Companies (all company records): {companies}",
        f"Companies with a research segment: {count('SELECT COUNT(*) FROM entities WHERE ' + scoped)}",
        f"Segments: {count('SELECT COUNT(DISTINCT segment) FROM entities WHERE ' + scoped)}",
    ]
    verdicts = dict(db.execute("SELECT verdict_class, COUNT(*) FROM grid g JOIN entities e "
                              "ON e.id=g.entity_id WHERE e.kind='company' AND g.review!='rejected' "
                              "GROUP BY verdict_class"))
    for english, stored in [('pass', 'pass'), ('partial', 'partial'), ('fail', 'fail'),
                            ('insufficient', 'insufficient')]:
        lines.append(f'Grid {english}: {verdicts.get(stored, 0)}')
    if set(verdicts) - {'pass', 'partial', 'fail', 'insufficient'}:
        raise ValueError('Unclassified grid rows')
    lines.append('Companies with gross margin (all stored facts): ' + str(count(
        "SELECT COUNT(DISTINCT f.entity_id) FROM facts f JOIN entities e ON e.id=f.entity_id "
        "WHERE e.kind='company' AND f.field='gross_margin_pct'")))
    lines.append('Companies with gross margin (visible evidence): ' + str(count(
        "SELECT COUNT(DISTINCT entity_id) FROM facts WHERE field='gross_margin_pct' AND "
        + VISIBLE + " AND entity_id IN (SELECT id FROM entities WHERE kind='company')")))
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=SNAPSHOT)
    parser.add_argument('--rebuild', action='store_true', help='Create a working database; refuses overwrite')
    parser.add_argument('--database', type=Path, default=DB, help='Destination when rebuilding')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        destination = args.database if args.rebuild else Path(temporary) / 'atlas.db'
        metadata = restore(args.snapshot, destination)
        with sqlite3.connect(f'{destination.resolve().as_uri()}?mode=ro', uri=True) as db:
            print(headline(db, metadata))


if __name__ == '__main__':
    main()
