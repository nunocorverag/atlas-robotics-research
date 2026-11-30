"""Recheck stored web evidence against cached pages, without invoking research agents.

Default is read-only. --apply takes a SQLite backup, updates statuses, exports the map,
and writes a reproducible audit. This checks saved snapshots, not today's live pages.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas.store import ROOT, VISIBLE, connect, now, rows
from atlas.verify import CACHE, verify_item, _blocked
from atlas.export import export_json, export_map


def cached_status(item):
    statuses = []
    for target in (item['url'], 'https://r.jina.ai/' + item['url']):
        path = CACHE / (hashlib.sha256(target.encode()).hexdigest() + '.txt')
        if path.exists():
            page = path.read_text(errors='replace')
            if not _blocked(page):
                statuses.append(verify_item(item, lambda _: page))
    for status in ('verified', 'derived', 'number_not_in_quote', 'number_on_page', 'quote_not_found'):
        if status in statuses:
            return status
    return 'unverified'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with connect() as db:
        if db.execute("SELECT 1 FROM jobs WHERE status='running'").fetchone():
            raise SystemExit('Wait until active jobs finish.')
        before = db.execute(f'SELECT count(*) FROM facts WHERE {VISIBLE}').fetchone()[0]
        changes, checked = [], 0
        for table in ('facts', 'voices'):
            for item in rows(db, f"SELECT * FROM {table} WHERE url LIKE 'http%' AND quote IS NOT NULL"):
                checked += 1
                status = cached_status(item)
                if status != item['verification']:
                    changes.append({'table': table, 'id': item['id'], 'old': item['verification'],
                                    'new': status, 'url': item['url']})
        result = {'checked_at': now(), 'mode': 'cached_snapshots', 'checked': checked,
                  'visible_before': before, 'changes': changes, 'applied': args.apply}
        if args.apply:
            stamp = now().replace(':', '').replace('+', '_')
            backup = ROOT / 'data/backups' / f'before_evidence_audit_{stamp}.sqlite'
            backup.parent.mkdir(exist_ok=True, parents=True)
            with sqlite3.connect(backup) as dst:
                db.backup(dst)
            for change in changes:
                # verified_at stays the original fetch time; this audit is not a new web fetch.
                db.execute(f"UPDATE {change['table']} SET verification=? WHERE id=?", (change['new'], change['id']))
            db.commit()
            result['backup'] = str(backup)
            result['visible_after'] = db.execute(f'SELECT count(*) FROM facts WHERE {VISIBLE}').fetchone()[0]
            export_map(db)
            export_json(db)
            out = ROOT / 'research_inbox/reports' / f'evidence_audit_{stamp}.json'
            out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
            result['report'] = str(out)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
