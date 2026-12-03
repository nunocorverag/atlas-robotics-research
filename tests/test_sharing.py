import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from test_remote import fake_turso


def _setup(root):
    from atlas.store import connect
    main = root / 'a.db'
    report = root / 'eval.md'
    report.write_text('# Evaluation', encoding='utf-8')
    with connect(main) as db:
        for jid in ('keep1', 'drop1', 'open1'):
            db.execute("INSERT INTO idea_evaluations(idea, created_at, json, md_path) VALUES (?, 'now', '{}', ?)",
                       (jid, str(report)))
            eid = db.execute('SELECT max(id) FROM idea_evaluations').fetchone()[0]
            db.execute("INSERT INTO jobs(id, kind, prompt, status, result_json, owner) VALUES (?, 'evaluation', 'q', 'done', ?, 'me')",
                       (jid, json.dumps({'evaluation': eid, 'markdown': str(report)})))
    return main, report


def test_only_kept_results_reach_the_durable_store_and_discard_removes_everything(monkeypatch):
    import atlas.remote as remote
    from atlas import sharing
    from atlas.store import connect
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        monkeypatch.setattr(remote, '_send', fake_turso(root / 'turso.db'))
        monkeypatch.setattr(remote, '_restored', False)
        monkeypatch.setattr(remote, 'USAGE_DB', root / 'u.db')
        main, report = _setup(root)
        with connect(main) as db:
            assert sharing.keep(db, 'keep1')
            assert sharing.discard(db, 'drop1')
            assert db.execute("SELECT count(*) FROM jobs WHERE id='drop1'").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM idea_evaluations WHERE idea='drop1'").fetchone()[0] == 0
        remote.save(main_db=main, usage_db=root / 'u.db', wait=True)
        stored = sqlite3.connect(root / 'turso.db').execute('SELECT tbl, data FROM atlas_rows').fetchall()
        assert {(t, json.loads(d).get('id') if t == 'jobs' else json.loads(d).get('idea')) for t, d in stored} == {
            ('jobs', 'keep1'), ('idea_evaluations', 'keep1')}
        assert all('owner' not in json.loads(d) for _, d in stored)  # the session token never leaves
        # the machine is wiped: only the kept result comes back, with its document
        main.unlink(); report.unlink()
        with connect(main):
            pass
        assert remote.restore(main_db=main, usage_db=root / 'u.db') == 2
        with sqlite3.connect(main) as db:
            assert db.execute('SELECT id, shared FROM jobs').fetchall() == [('keep1', 1)]
            assert db.execute('SELECT idea, shared FROM idea_evaluations').fetchall() == [('keep1', 1)]
        assert report.read_text(encoding='utf-8') == '# Evaluation'
        # discarding a kept result removes it from the durable store too
        with connect(main) as db:
            sharing.discard(db, 'keep1')
        assert sqlite3.connect(root / 'turso.db').execute('SELECT count(*) FROM atlas_rows').fetchone()[0] == 0


def test_only_the_launching_session_decides():
    from atlas.sharing import can_decide
    job = {'id': 'x', 'kind': 'evaluation', 'status': 'done', 'shared': 0, 'owner': 'me'}
    assert can_decide(job, 'me', local=False)
    assert not can_decide(job, 'someone else', local=False)
    assert not can_decide(job, None, local=False)
    assert can_decide(job, None, local=True)
    assert not can_decide(dict(job, shared=1), 'me', local=False)
    assert not can_decide(dict(job, status='running'), 'me', local=False)
    assert not can_decide(dict(job, kind='research'), 'me', local=True)
