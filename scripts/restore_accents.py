"""Restore missing Spanish diacritics in free-text fields with the local model, guarded.

Research agents often wrote Spanish without accents ("Investigacion", "robotica"). This walks the
free-text fields of every research batch and of the database, asks Ollama to add the missing accents,
and accepts an answer only if removing every diacritic from it gives back exactly the original text.
So no word, number, name or punctuation can change. Quotes, URLs, names and enums are never touched.

Usage: .venv/bin/python scripts/restore_accents.py [--dry-run]
"""
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'data/cache/accents.json'
TEXT_KEYS = {'summary', 'who_pays', 'business_model', 'notes', 'bio', 'influence', 'role', 'claim',
             'q1_plazo', 'q2_venta_repetida', 'q3_sustituto', 'verdict', 'derivation', 'country'}
LIST_KEYS = {'gaps'}
ACCENTED = re.compile('[áéíóúñüÁÉÍÓÚÑÜ¿¡]')
# Words that in this corpus almost always need an accent; a text with none of them is left alone.
HINT = re.compile(r'\b(\w+cion|\w+sion|robotica|tecnologia|segun|mas|tambien|ano|anos|dolares|pais|'
                  r'paises|despues|unico|unica|ingenieria|compania|economia|politica|publica|publico|'
                  r'numero|ultimo|ultima|aun|asi|esta|estan|dia|dias|via|fundo|cofundo|dirigio|'
                  r'trabajo|recibio|gano|vendio|compro|levanto|lidero|millon|inversion|investigacion|'
                  r'catedra|catedratico|fisica|medica|academica|autonoma|autonomia|mineria|energia)\b', re.I)


def plain(text):
    text = text.replace('¿', '').replace('¡', '')
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))


def ask(text):
    prompt = ('Agrega las tildes y la letra ñ que faltan en este texto en español. No cambies nada más: '
              'ni palabras, ni orden, ni puntuación, ni números, ni nombres propios o palabras en otros '
              'idiomas. Devuelve solo el texto corregido, sin comillas ni comentarios.\n\n' + text)
    payload = {'model': 'qwen3.5:9b', 'prompt': prompt, 'stream': False, 'think': False,
               'options': {'temperature': 0, 'num_ctx': 8192}}
    req = Request('http://127.0.0.1:11434/api/generate', data=json.dumps(payload).encode(),
                  headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=180) as r:
        return json.load(r)['response'].strip()


def needs(text):
    return isinstance(text, str) and len(text) > 3 and not ACCENTED.search(text) and HINT.search(text)


TOKEN = re.compile(r'\w+|\W+')


def merge(original, answer):
    """Keep the model's accents only on words that differ from the original by diacritics alone.

    The model sometimes also fixes grammar ("y" to "e", commas). Aligning word by word on the
    accent-free form keeps every other token exactly as it was."""
    from difflib import SequenceMatcher
    a, b = TOKEN.findall(original), TOKEN.findall(answer)
    pb = [plain(t) for t in b]
    out = list(a)
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, pb, autojunk=False).get_opcodes():
        if tag == 'equal':
            out[i1:i2] = b[j1:j2]
    result = ''.join(out)
    return result if plain(result) == original else original


cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
cache = {k: v for k, v in cache.items() if v is not None}  # rejected answers were not kept: ask again
stats = {'fixed': 0, 'rejected': 0, 'skipped': 0}


def fix(text):
    if not needs(text):
        stats['skipped'] += 1
        return text
    if text not in cache:
        try:
            out = ask(text)
        except Exception:
            return text
        cache[text] = out
        if len(cache) % 25 == 0:
            CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    fixed = merge(text, cache[text])
    if fixed != text:
        stats['fixed'] += 1
        return fixed
    stats['rejected'] += 1
    return text


def walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in TEXT_KEYS and isinstance(v, str):
                node[k] = fix(v)
            elif k in LIST_KEYS and isinstance(v, list):
                node[k] = [fix(x) if isinstance(x, str) else x for x in v]
            elif k not in ('quote', 'url', 'name', 'aliases', 'publisher'):
                walk(v)
    elif isinstance(node, list):
        for item in node:
            walk(item)


def main(dry=False):
    files = sorted((ROOT / 'research_inbox').glob('*.json')) + sorted((ROOT / 'research_inbox/jobs').glob('*.json'))
    for path in files:
        data = json.loads(path.read_text())
        before = json.dumps(data, ensure_ascii=False)
        walk(data)
        if not dry and json.dumps(data, ensure_ascii=False) != before:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        print(path.name, stats, flush=True)
    db = sqlite3.connect(ROOT / 'data/atlas.db')
    columns = {'entities': ['who_pays', 'business_model', 'notes', 'bio', 'influence', 'role', 'country'],
               'facts': ['claim', 'derivation'], 'voices': ['claim'], 'gaps': ['text'],
               'grid': ['q1_plazo', 'q2_venta_repetida', 'q3_sustituto', 'verdict'],
               'segment_summaries': ['summary']}
    for table, cols in columns.items():
        key = 'entity_id' if table == 'grid' else 'rowid'
        for row in db.execute(f'SELECT {key},{",".join(cols)} FROM {table}').fetchall():
            for col, value in zip(cols, row[1:]):
                new = fix(value) if isinstance(value, str) else value
                if new != value and not dry:
                    db.execute(f'UPDATE {table} SET {col}=? WHERE {key}=?', (new, row[0]))
        print(table, stats, flush=True)
    db.commit()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))


if __name__ == '__main__':
    main('--dry-run' in sys.argv)
