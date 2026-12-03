"""SQLite storage and importers for Atlas."""
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data/atlas.db'
SEGMENTS = {'vision computacional', 'conduccion autonoma', 'sensores y lidar', 'brazos colaborativos', 'humanoides', 'robotica de consumo', 'logistica y almacen', 'herramientas para robotica', 'protesis roboticas', 'cuadrupedos', 'inspeccion y campo', 'componentes', 'software para robots', 'defensa'}

# A fact or voice is shown (map, grid, answers) when its source checked out and nobody rejected it.
GOOD_VERIFICATION = ('verified', 'internal_source')
VISIBLE = "verification IN ('verified','internal_source') AND review!='rejected'"

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(s).casefold()) if not unicodedata.combining(c)).strip()

SUFFIXES = ('robotics', 'robotic', 'technologies', 'technology', 'inc', 'ag', 'ltd', 'co', 'corp', 'gmbh', 'sa')

def key(name):
    """Identity key for merging: 'Unitree Robotics', 'Unitree' and 'Boston Dynamics (Spot)' collapse."""
    k = re.sub(r'\([^)]*\)', ' ', norm(name))
    words = re.sub(r'[^\w]+', ' ', k).split()
    while len(words) > 1 and words[-1] in SUFFIXES:
        words.pop()
    return ' '.join(words)

def find_entity(db, name):
    k = key(name)
    for row in db.execute('SELECT id,name,aliases FROM entities'):
        if k in [key(row['name']), *[key(a) for a in json.loads(row['aliases'] or '[]')]]:
            return row['id']
    return None

def connect(path=DB):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS cohorts(id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, name TEXT, program TEXT, geography TEXT, event_date TEXT, source_url TEXT, source_quote TEXT, notes TEXT);
    CREATE TABLE IF NOT EXISTS radar_entries(id INTEGER PRIMARY KEY, cohort_id INTEGER REFERENCES cohorts(id), name TEXT NOT NULL, tagline TEXT, layer TEXT NOT NULL DEFAULT 'sin_clasificar' CHECK(layer IN ('robot_completo','componentes','datos','modelos','software','servicio','no_robotica','sin_clasificar')), layer_origin TEXT NOT NULL DEFAULT 'lista' CHECK(layer_origin IN ('lista','modelo','revision')), layer_reason TEXT, source_url TEXT, entity_id INTEGER REFERENCES entities(id), status TEXT DEFAULT 'nueva', UNIQUE(cohort_id,name));
    CREATE TABLE IF NOT EXISTS radar_entry_jobs(entry_id INTEGER REFERENCES radar_entries(id), job_id TEXT REFERENCES jobs(id), PRIMARY KEY(entry_id,job_id));
    CREATE TABLE IF NOT EXISTS idea_evaluations(id INTEGER PRIMARY KEY, idea TEXT, created_at TEXT, backend TEXT, verdict_class TEXT, json TEXT, md_path TEXT, docx_path TEXT);
    CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY, ts TEXT, sender TEXT, from_advisor INTEGER, body TEXT, media_kind TEXT, media_path TEXT, source_file TEXT, UNIQUE(ts,sender,body));
    CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, opened_ts TEXT, closed_ts TEXT, title TEXT, summary TEXT, status TEXT, status_manual INTEGER DEFAULT 0, reply_draft TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS request_messages(request_id INTEGER REFERENCES requests(id), message_id INTEGER REFERENCES chat_messages(id), PRIMARY KEY(request_id,message_id));
    CREATE TABLE IF NOT EXISTS media_text(path TEXT PRIMARY KEY, text TEXT, entities_json TEXT, backend TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, name TEXT, tagline TEXT, request_id INTEGER REFERENCES requests(id), entity_id INTEGER REFERENCES entities(id), status TEXT DEFAULT 'nueva', job_id TEXT REFERENCES jobs(id), note TEXT, UNIQUE(name,request_id));
    CREATE TABLE IF NOT EXISTS request_entities(request_id INTEGER REFERENCES requests(id), entity_id INTEGER REFERENCES entities(id), PRIMARY KEY(request_id,entity_id));
    CREATE TABLE IF NOT EXISTS entities(id INTEGER PRIMARY KEY, name TEXT UNIQUE, aliases TEXT DEFAULT '[]', segment TEXT, country TEXT, founded_year INTEGER, status TEXT, outcome TEXT, who_pays TEXT, business_model TEXT, notes TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, entity_id INTEGER REFERENCES entities(id), segment TEXT, field TEXT, value TEXT, unit TEXT, usd_value REAL, as_of TEXT, layer TEXT, claim TEXT, url TEXT, quote TEXT, publisher TEXT, published TEXT, origin TEXT, verification TEXT DEFAULT 'unverified', verified_at TEXT, review TEXT DEFAULT 'pending', created_at TEXT, derivation TEXT, UNIQUE(entity_id,segment,field,value,url));
    CREATE TABLE IF NOT EXISTS grid(entity_id INTEGER PRIMARY KEY REFERENCES entities(id), q1_plazo TEXT, q2_venta_repetida TEXT, q3_sustituto TEXT, verdict TEXT, origin TEXT, review TEXT, q4_margen TEXT, verdict_class TEXT);
    CREATE TABLE IF NOT EXISTS embeddings(kind TEXT, ref_id INTEGER, model TEXT, text_hash TEXT, vector BLOB, PRIMARY KEY(kind,ref_id,model));
    CREATE TABLE IF NOT EXISTS methods(id TEXT PRIMARY KEY, name TEXT, requires TEXT, no_capital INTEGER, false_method INTEGER, source TEXT);
    CREATE TABLE IF NOT EXISTS entity_methods(entity_id INTEGER, method_id TEXT, PRIMARY KEY(entity_id,method_id));
    CREATE TABLE IF NOT EXISTS relations(source_entity INTEGER, type TEXT, target_entity INTEGER, fact_id INTEGER, UNIQUE(source_entity,type,target_entity,fact_id));
    CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, entity_id INTEGER, name TEXT, price_usd REAL, price_fact_id INTEGER, notes TEXT, UNIQUE(entity_id,name));
    CREATE TABLE IF NOT EXISTS voices(id INTEGER PRIMARY KEY, external_id TEXT, entity_id INTEGER, layer TEXT, stance TEXT, claim TEXT, url TEXT, quote TEXT, publisher TEXT, published TEXT, verification TEXT DEFAULT 'unverified', verified_at TEXT, review TEXT DEFAULT 'pending', origin TEXT, segment TEXT, UNIQUE(entity_id,layer,claim,url));
    CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, segment TEXT, entity_id INTEGER, text TEXT, origin TEXT, UNIQUE(segment,entity_id,text));
    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT, prompt TEXT, backend TEXT, status TEXT, started TEXT, finished TEXT, log TEXT, result_json TEXT);
    CREATE TABLE IF NOT EXISTS segment_summaries(segment TEXT, summary TEXT, origin TEXT, PRIMARY KEY(segment, origin));
    CREATE TABLE IF NOT EXISTS job_facts(job_id TEXT REFERENCES jobs(id), fact_id INTEGER REFERENCES facts(id), PRIMARY KEY(job_id,fact_id));
    CREATE TABLE IF NOT EXISTS summary_versions(id INTEGER PRIMARY KEY, job_id TEXT, segment TEXT, result_json TEXT, created_at TEXT);
    ''')
    # People and events live next to companies: kind tells them apart (company, person, actor, event).
    columns = {r['name'] for r in db.execute('PRAGMA table_info(entities)')}
    for column, ddl in (('kind', "TEXT DEFAULT 'company'"), ('role', 'TEXT'), ('affiliation', 'TEXT'),
                        ('bio', 'TEXT'), ('influence', 'TEXT')):
        if column not in columns:
            db.execute(f'ALTER TABLE entities ADD COLUMN {column} {ddl}')
    db.commit()
    for column in ('q4_margen', 'verdict_class'):
        if column not in {r['name'] for r in db.execute('PRAGMA table_info(grid)')}:
            db.execute(f'ALTER TABLE grid ADD COLUMN {column} TEXT')
    for table in ('facts', 'voices'):
        if 'fetch_failed_at' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
            db.execute(f'ALTER TABLE {table} ADD COLUMN fetch_failed_at TEXT')
    db.commit()
    if 'parent_job_id' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
        db.execute('ALTER TABLE jobs ADD COLUMN parent_job_id TEXT REFERENCES jobs(id)')
        db.commit()
    # shared: 1 once someone chose to keep the result in the shared archive; owner: random per-browser-session token
    for table, column, ddl in (('jobs', 'shared', 'INTEGER NOT NULL DEFAULT 0'), ('jobs', 'owner', 'TEXT'),
                               ('idea_evaluations', 'shared', 'INTEGER NOT NULL DEFAULT 0')):
        if column not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
            db.commit()
    return db

def rows(db, sql, args=()):
    return [dict(x) for x in db.execute(sql, args)]

def entity(db, name, **attrs):
    found = find_entity(db, name)
    aliases = attrs.pop('aliases', []) or []
    allowed = ['segment','country','founded_year','status','outcome','who_pays','business_model','notes',
               'kind','role','affiliation','bio','influence']
    values = {k: attrs.get(k) for k in allowed if attrs.get(k) is not None}
    if found:
        old = db.execute('SELECT aliases FROM entities WHERE id=?', (found,)).fetchone()
        merged = list(dict.fromkeys(json.loads(old['aliases'] or '[]') + aliases + ([name] if norm(name) != norm(db.execute('SELECT name FROM entities WHERE id=?',(found,)).fetchone()[0]) else [])))
        values['aliases'] = json.dumps(merged, ensure_ascii=False)
        # Profile text is filled, never overwritten: a narrow later job (say, Latin American distributors)
        # must not replace a fuller profile. Segment is the exception: legacy labels were coarse
        # (Unitree sat under humanoides) and the newer research classifies better.
        current = dict(db.execute('SELECT * FROM entities WHERE id=?', (found,)).fetchone())
        for k in list(values):
            if k not in ('segment', 'aliases') and current.get(k) not in (None, ''):
                values.pop(k)
        # 'company' is only the column default: an unclassified entity first created as a relation target
        # (a person named by a company's batch before the people section ran) can still become a person.
        if attrs.get('kind') and attrs['kind'] != current.get('kind') and not current.get('segment') \
                and current.get('kind') in (None, '', 'company', 'actor'):
            values['kind'] = attrs['kind']
        values['updated_at'] = now()
        db.execute('UPDATE entities SET '+','.join(f'{k}=?' for k in values)+' WHERE id=?', (*values.values(),found))
        return found
    cols = {'name':name,'aliases':json.dumps(aliases,ensure_ascii=False),'created_at':now(),'updated_at':now(),**values}
    cur=db.execute('INSERT INTO entities('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')', tuple(cols.values()))
    return cur.lastrowid

def add_fact(db, fact, entity_id=None, segment=None, origin=None, review='pending', verification='unverified'):
    value=fact.get('value')
    if value is None: return None
    cols={k:fact.get(k) for k in ('field','unit','usd_value','as_of','layer','claim','url','quote','publisher','published','derivation')}
    cols.update(entity_id=entity_id,segment=segment,value=str(value),origin=origin,review=review,verification=verification,created_at=now())
    row=db.execute('SELECT id FROM facts WHERE entity_id IS ? AND segment IS ? AND field=? AND value=? AND url IS ?', (entity_id,segment,cols['field'],cols['value'],cols['url'])).fetchone()
    if row: return row[0]
    db.execute('INSERT OR IGNORE INTO facts('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',tuple(cols.values()))
    row=db.execute('SELECT id FROM facts WHERE entity_id IS ? AND segment IS ? AND field=? AND value=? AND url IS ?', (entity_id,segment,cols['field'],cols['value'],cols['url'])).fetchone()
    return row[0] if row else None

def import_legacy(db, root=ROOT):
    cases=json.loads((root/'data/cases.json').read_text())
    methods=json.loads((root/'data/methods.json').read_text())
    for m in methods:
        db.execute('INSERT OR REPLACE INTO methods VALUES(?,?,?,?,?,?)',(str(m['id']),m['name'],m.get('requires'),int(bool(m.get('no_capital'))),int(bool(m.get('false_method'))),json.dumps(m.get('source'))))
    for c in cases:
        eid=entity(db,c['name'],segment=c['segment'],founded_year=c.get('founded_year'),outcome=c.get('outcome'),who_pays=c.get('who_pays'),notes=c.get('notes'))
        source=c.get('source') or {}
        for field in ('founded_year','end_year','capital_musd','years_to_first_paying_customer'):
            if c.get(field) is None: continue
            src=(c.get('numeric_sources') or {}).get(field) or source
            mapped='capital_raised_musd' if field=='capital_musd' else field
            add_fact(db,{'field':mapped,'value':c[field],'unit':'MUSD' if field=='capital_musd' else None,'layer':'entregable','claim':f'{mapped}: {c[field]}','url':src.get('file'),'quote':src.get('quote')},eid,origin='legacy',review='approved',verification='internal_source')
        g=c.get('grid') or {}
        db.execute('INSERT OR IGNORE INTO grid(entity_id,q1_plazo,q2_venta_repetida,q3_sustituto,verdict,origin,review,q4_margen,verdict_class) VALUES(?,?,?,?,?,?,?,?,?)',(eid,g.get('q1_plazo'),g.get('q2_venta_repetida'),g.get('q3_sustituto'),g.get('verdict'),'legacy','approved',g.get('q4_margen'),g.get('verdict_class')))
        if c.get('method_id') is not None: db.execute('INSERT OR IGNORE INTO entity_methods VALUES(?,?)',(eid,str(c['method_id'])))
    db.commit()
    return len(cases)

def add_relation(db, source, rtype, target, fact_id=None):
    """One row per (source, type, target). SQLite's UNIQUE treats NULL fact ids as distinct, so check first."""
    row = db.execute('SELECT rowid, fact_id FROM relations WHERE source_entity=? AND type=? AND target_entity=?',
                     (source, rtype, target)).fetchone()
    if row is None:
        db.execute('INSERT INTO relations VALUES(?,?,?,?)', (source, rtype, target, fact_id))
    elif row['fact_id'] is None and fact_id is not None:
        db.execute('UPDATE relations SET fact_id=? WHERE rowid=?', (fact_id, row['rowid']))

def import_batch(db, batch, origin=None, approve=False):
    origin=origin or batch.get('batch') or 'unknown'
    # Older vision jobs used the broader software segment. Preserve raw inbox files.
    vision = 'vision computacional' in norm(batch.get('prompt', ''))
    if vision:
        batch = {**batch, 'companies': [
            {**c, 'segment': 'vision computacional'} if c.get('segment') == 'software para robots' else c
            for c in batch.get('companies', [])]}
    is_job = db.execute('SELECT 1 FROM jobs WHERE id=?', (origin,)).fetchone()

    def link_fact(fid):
        if is_job and fid is not None:
            db.execute('INSERT OR IGNORE INTO job_facts VALUES(?,?)', (origin, fid))
    # Segment facts, summaries and gaps belong to the batch's dominant segment.
    segs=[c.get('segment') for c in batch.get('companies',[]) if c.get('segment')]
    segment=max(set(segs),key=segs.count) if segs else batch.get('segment_label')
    if segment and batch.get('summary'):
        db.execute('INSERT OR REPLACE INTO segment_summaries VALUES(?,?,?)',(segment,batch['summary'],origin))
    fact_ids={}
    for company in batch.get('companies',[]):
        eid=entity(db,company['name'],**{k:v for k,v in company.items() if k in ('aliases','segment','country','founded_year','status','outcome','who_pays','business_model','notes','kind')})
        for f in company.get('facts',[]):
            fid=add_fact(db,f,eid,origin=origin,review='approved' if approve else 'pending')
            link_fact(fid)
            if f.get('id'): fact_ids[f['id']]=fid
        g=company.get('grid') or {}
        if g:
            db.execute('INSERT OR IGNORE INTO grid(entity_id,q1_plazo,q2_venta_repetida,q3_sustituto,verdict,origin,review,q4_margen,verdict_class) VALUES(?,?,?,?,?,?,?,?,?)',(eid,g.get('q1_plazo'),g.get('q2_venta_repetida'),g.get('q3_sustituto'),g.get('verdict'),origin,'approved' if approve else 'pending',g.get('q4_margen'),g.get('verdict_class')))
        for mid in company.get('method_ids',[]): db.execute('INSERT OR IGNORE INTO entity_methods VALUES(?,?)',(eid,str(mid)))
        for p in company.get('products',[]):
            db.execute('INSERT OR IGNORE INTO products(entity_id,name,price_usd,price_fact_id,notes) VALUES(?,?,?,?,?)',(eid,p['name'],p.get('price_usd'),fact_ids.get(p.get('price_fact_id')),p.get('notes')))
        for rel in company.get('relations',[]):
            target=entity(db,rel['target'])
            add_relation(db,eid,rel['type'],target,fact_ids.get(rel.get('fact_id')))
    for person in batch.get('people',[]):
        pid=entity(db,person['name'],kind='person',**{k:v for k,v in person.items() if k in ('aliases','country','role','affiliation','bio','influence','notes')})
        for f in person.get('facts',[]):
            fid=add_fact(db,f,pid,origin=origin,review='approved' if approve else 'pending')
            link_fact(fid)
            if f.get('id'): fact_ids[f['id']]=fid
        for rel in person.get('relations',[]):
            target=entity(db,rel['target'],**({'kind':rel['target_kind']} if rel.get('target_kind') else {}))
            add_relation(db,pid,rel['type'],target,fact_ids.get(rel.get('fact_id')))
    for f in batch.get('segment_facts',[]):
        link_fact(add_fact(db,f,segment=f.get('segment') or segment,origin=origin,review='approved' if approve else 'pending'))
    for v in batch.get('voices',[]):
        # Agents sometimes write the speaker into `entity` ("Unitree (respuesta oficial)"). Attach the voice to
        # the company when it resolves, otherwise to the segment; never invent an entity for a speaker.
        eid=find_entity(db,v.get('entity') or '')
        if db.execute('SELECT 1 FROM voices WHERE claim=? AND url IS ?',(v.get('claim'),v.get('url'))).fetchone(): continue
        db.execute('''INSERT OR IGNORE INTO voices(external_id,entity_id,layer,stance,claim,url,quote,publisher,published,review,origin,segment) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',(v.get('id'),eid,v.get('layer'),v.get('stance'),v.get('claim'),v.get('url'),v.get('quote'),v.get('publisher') or v.get('entity'),v.get('published'),'approved' if approve else 'pending',origin,segment))
    for gap in batch.get('gaps',[]): db.execute('INSERT OR IGNORE INTO gaps(segment,text,origin) VALUES(?,?,?)',(segment,gap,origin))
    db.commit()
    return len(batch.get('companies',[]))

def import_inbox(db, root=ROOT, approve=False):
    count=0
    paths=sorted((root/'research_inbox').glob('*.json'))+sorted((root/'research_inbox/jobs').glob('*.json'))
    for path in paths:
        count+=import_batch(db,json.loads(path.read_text()),path.stem,approve)
    return count
