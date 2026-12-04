"""Incremental local embeddings and keyword plus cosine ranking."""
import hashlib
import json
import math
from urllib.request import Request, urlopen

from .config import load
from .models import RUNTIME, before_call
from .context import FACT_SELECT
from .store import norm, rows


def documents(db):
    for row in rows(db, FACT_SELECT):
        yield 'fact', row['id'], ' '.join(str(row.get(k) or '') for k in ('name', 'entity_segment', 'field', 'claim', 'quote'))
    for row in rows(db, "SELECT * FROM entities WHERE segment IS NOT NULL"):
        yield 'entity', row['id'], ' '.join(str(row.get(k) or '') for k in ('name', 'segment', 'country', 'who_pays', 'business_model'))


def embed_texts(texts, model=None):
    before_call()
    model = model or load()['models']['embedding']
    payload = json.dumps({'model': model, 'input': texts}).encode()
    req = Request('http://127.0.0.1:11434/api/embed', data=payload, headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=120) as response:
        return json.load(response)['embeddings']


def embed(db, batch_size=32, embedder=embed_texts):
    model = load()['models']['embedding']
    pending = []
    for kind, ref_id, content in documents(db):
        digest = hashlib.sha256(content.encode()).hexdigest()
        old = db.execute('SELECT text_hash FROM embeddings WHERE kind=? AND ref_id=? AND model=?', (kind, ref_id, model)).fetchone()
        if not old or old[0] != digest:
            pending.append((kind, ref_id, content, digest))
    for i in range(0, len(pending), batch_size):
        batch = pending[i:i + batch_size]
        vectors = embedder([x[2] for x in batch], model)
        if len(vectors) != len(batch):
            raise ValueError('Embedding count mismatch')
        db.executemany('INSERT OR REPLACE INTO embeddings VALUES(?,?,?,?,?)',
                       [(kind, ref_id, model, digest, json.dumps(vector).encode())
                        for (kind, ref_id, _, digest), vector in zip(batch, vectors)])
        db.commit()
    return len(pending)


def cosine(a, b):
    if len(a) != len(b) or not a:
        return 0.0
    denom = math.sqrt(sum(x*x for x in a) * sum(x*x for x in b))
    return sum(x*y for x, y in zip(a, b)) / denom if denom else 0.0


def rank(db, query, items, kind, text_fn, limit=40, embedder=embed_texts):
    tokens = {x for x in norm(query).split() if len(x) > 3} - {'como', 'para', 'sobre', 'analisis', 'dame', 'which', 'what', 'that', 'with', 'from', 'have', 'does', 'their', 'there', 'about', 'company', 'companies', 'empresa', 'empresas'}
    model = load()['models']['embedding']
    vectors = {r['ref_id']: json.loads(r['vector']) for r in rows(db, 'SELECT ref_id,vector FROM embeddings WHERE kind=? AND model=?', (kind, model))}
    try:
        query_vector = embedder([query], model)[0] if vectors and (RUNTIME.get() or {}).get('default') != 'gemini' else None
    except (OSError, TimeoutError, ValueError, KeyError):
        query_vector = None
    cfg = load().get('retrieval', {})
    kw_weight = cfg.get('keyword_weight', 0.65)
    semantic_weight = cfg.get('semantic_weight', 0.35)
    def score(item):
        hay = norm(text_fn(item))
        kw = sum(t[:max(5, len(t) - 3)] in hay for t in tokens) / max(1, len(tokens))  # stem: plurals and inflections still match
        semantic = max(0, cosine(query_vector, vectors[item['id']])) if query_vector and item['id'] in vectors else 0
        return kw_weight * kw + semantic_weight * semantic
    return [item for item in sorted(items, key=score, reverse=True) if score(item) > 0][:limit]
