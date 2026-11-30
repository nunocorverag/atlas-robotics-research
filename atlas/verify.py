"""Source verification and numeric guardrails.

A fact is only as good as the page behind it. For every fact or voice with a URL and a quote,
the verifier fetches the page and assigns one status:

- verified:            the quote is on the page and the number is in the quote
- number_on_page:      the quote is not literal (paraphrase, translation) but the number is on the page
- derived:             the fact is declared as computed from a quoted figure (field `derivation`)
- number_not_in_quote: the quote is on the page but does not contain the fact's number
- quote_not_found:     neither the quote nor the number is on the page
- fetch_failed:        the page could not be read (blocked, timeout, paywall)
- internal_source:     the source is one of the weekly deliverables, not a URL
- unverified:          no URL or no quote
"""
import gzip
import hashlib
import html
import re
import threading
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .store import ROOT, now

CACHE = ROOT / 'data/cache'
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/128.0 Safari/537.36')
BLOCK_MARKERS = ('just a moment', 'attention required', 'request time-out', 'access denied',
                 'enable javascript and cookies', 'captcha', 'are you a robot')
GOOD = ('verified', 'internal_source')
NUMBER = re.compile(r'(?<![\w])\d[\d,.]*(?:\s*(?:million|billion|millones|mil|MUSD|USD|%))?', re.I)

WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8,
         'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12, 'twenty': 20, 'thirty': 30, 'forty': 40,
         'fifty': 50, 'hundred': 100, 'thousand': 1000,
         'uno': 1, 'dos': 2, 'tres': 3, 'cuatro': 4, 'cinco': 5, 'seis': 6, 'siete': 7, 'ocho': 8,
         'nueve': 9, 'diez': 10, 'once': 11, 'doce': 12, 'cien': 100}
SCALES = {'thousand': 1e3, 'k': 1e3, 'mil': 1e3, 'million': 1e6, 'millones': 1e6, 'millon': 1e6,
          'mn': 1e6, 'm': 1e6, 'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'mil millones': 1e9,
          'trillion': 1e12, 'billones': 1e12, '万': 1e4, '亿': 1e8, '万亿': 1e12}
AMOUNT = re.compile(
    r'(\d+(?:[.,]\d+)*)[\s-]*(mil millones|万亿|亿|万|trillion|billion|million|millones|millon|'
    r'thousand|billones|bn\b|mn\b|mil\b|k\b|m\b|b\b)?', re.I)


def normalize(s):
    s = html.unescape(re.sub(r'<[^>]*>', ' ', s or ''))
    s = ''.join(c for c in unicodedata.normalize('NFKD', s.casefold()) if not unicodedata.combining(c))
    s = re.sub(r'(?<=\d)[,.](?=\d{3}(?:\D|$))', '', s)
    return re.sub(r'[^\w\d]+', ' ', s).strip()


def page_text(raw):
    """Visible text of an HTML page (scripts and styles removed)."""
    raw = re.sub(r'(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>', ' ', raw)
    return html.unescape(re.sub(r'<[^>]*>', ' ', raw))


def _to_float(token):
    t = token.strip()
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', t):
        t = t.replace(',', '')
    elif re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d+)?', t):
        t = t.replace('.', '').replace(',', '.')
    else:
        t = t.replace(',', '.') if t.count(',') == 1 and '.' not in t and len(t.split(',')[1]) != 3 else t.replace(',', '')
    try:
        return float(t)
    except ValueError:
        return None


def amounts(text, strict=False):
    """Every number in a text, both as written and scaled to units (4.5 million -> 4.5 and 4.5e6)."""
    text = (text or '').casefold()
    found = set()
    for m in AMOUNT.finditer(text):
        token = m.group(1)
        # An explicit scale disambiguates English decimals: 4.202 billion, not 4202 billion.
        n = float(token) if m.group(2) and re.fullmatch(r'\d+\.\d+', token) else _to_float(token)
        if n is None:
            continue
        if not strict:
            found.add(n)
        scale = (m.group(2) or '').strip()
        attached = not re.search(r'\d\s', m.group(0))
        if scale in SCALES and (len(scale) > 1 or attached):  # '$1.2B' yes, '50 m' (meters) no
            found.add(n * SCALES[scale])
        else:
            found.add(n)
    for m in re.finditer(r'(\d+(?:[.,]\d+)?)\s*(millones|millon|mil millones)\s+y\s+medio', text):
        n = _to_float(m.group(1))
        if n is not None:
            found.add((n + 0.5) * SCALES[m.group(2)])  # "2 millones y medio" -> 2.5e6
    if re.search(r'(?<![\d.,]\s)(?<!\d)\bmil millones\b', text):
        found.add(1e9)  # "cerca de mil millones de pesos"
    for word, n in WORDS.items():
        if re.search(r'\b' + word + r'\b', text):
            if not strict or not re.search(r'\b' + word + r'[\s-]+(?:million|billion|thousand)\b', text):
                found.add(float(n))
            for scale, mult in (('million', 1e6), ('billion', 1e9), ('thousand', 1e3)):
                if re.search(r'\b' + word + r'[\s-]+' + scale, text):
                    found.add(n * mult)
    return found


def _candidates(value, unit):
    try:
        n = float(str(value).replace(',', ''))
    except (TypeError, ValueError):
        return []
    n = abs(n)  # losses are stored negative, sources write "a loss of 790 million"
    out = [n]
    if unit and re.fullmatch(r'M[A-Z]{3}', str(unit).upper()) and str(unit).upper() != 'MXN':
        out = [n * 1e6]  # MUSD, MCNY, MHKD, MCHF, MKRW: millions of a currency
    return out


def _close(a, b):
    return a == b or (b != 0 and abs(a - b) / abs(b) <= 1e-9)


def number_in_text(value, text, unit=None):
    found = amounts(text, strict=bool(unit))
    return any(_close(c, f) for c in _candidates(value, unit) for f in found)


def number_in_quote(value, quote, unit=None):
    return number_in_text(value, quote, unit)


def numeric_forms(value):
    try:
        n = float(str(value).replace(',', ''))
    except (ValueError, TypeError):
        return set()
    forms = {f'{n:g}', f'{n:,.0f}', f'{n:.2f}', f'{n:.1f}'}
    if n.is_integer():
        forms.add(str(int(n)))
    return {normalize(x) for x in forms if x}


def quote_matches(quote, page):
    # A similar sentence is not a literal quote. In particular, never fuzzy-match digits.
    q, p = normalize(quote), normalize(page)
    return bool(q and re.search(r'(?<!\w)' + re.escape(q) + r'(?!\w)', p))


def _decode(data, encoding):
    if data[:2] == b'\x1f\x8b' or encoding == 'gzip':
        data = gzip.decompress(data)
    elif encoding == 'deflate':
        data = zlib.decompress(data)
    return data.decode('utf-8', 'replace')


def _blocked(text):
    head = text[:3000].casefold()
    return len(text) < 1500 and any(m in head for m in BLOCK_MARKERS) or 'cf-browser-verification' in head


def _get(url):
    # r.jina.ai rejects browser user agents; plain sites often reject anything else.
    headers = {'User-Agent': 'AtlasResearch/1.0'} if 'r.jina.ai' in url else {
        'User-Agent': UA, 'Accept-Language': 'en,es;q=0.8,zh;q=0.6'}
    req = Request(url, headers=headers)
    with urlopen(req, timeout=25) as r:
        text = _decode(r.read(6_000_000), r.headers.get('Content-Encoding'))
    if _blocked(text):
        raise OSError('blocked')
    return text


def fetch(url, cache=CACHE, reader=False, refresh=False):
    """Fetch a page, caching it. reader=True goes through r.jina.ai (renders JavaScript pages)."""
    cache.mkdir(parents=True, exist_ok=True)
    target = url if not reader else 'https://r.jina.ai/' + url.removeprefix('https://r.jina.ai/')
    path = cache / (hashlib.sha256(target.encode()).hexdigest() + '.txt')
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 7 * 86400:
        text = path.read_text(errors='replace')
        if not _blocked(text) and not text.startswith('\x1f'):
            return text
    text = _get(target)
    path.write_text(text)
    return text


def verify_item(item, fetcher=None, refresh=False):
    url, quote = item.get('url'), item.get('quote')
    if not url or not quote:
        return 'unverified'
    if not url.startswith(('http://', 'https://')):
        return 'internal_source' if item.get('origin') == 'legacy' else 'unverified'
    value, unit = item.get('value'), item.get('unit')
    numeric = value is not None and bool(_candidates(value, unit))
    pages = []
    loaders = [lambda: fetcher(url)] if fetcher else [lambda: fetch(url, refresh=refresh), lambda: fetch(url, reader=True, refresh=refresh)]
    for load in loaders:
        try:
            pages.append(page_text(load()))
        except Exception:
            continue
        if quote_matches(quote, pages[-1]):
            if item.get('derivation'):
                return 'derived'
            if not numeric or number_in_quote(value, quote, unit):
                return 'verified'
            return 'number_not_in_quote'
    if not pages:
        return 'fetch_failed'
    if item.get('derivation'):
        return 'quote_not_found'
    if numeric and any(number_in_text(value, p, unit) for p in pages):
        return 'number_on_page'
    return 'quote_not_found'


def verify(db, pending=True, fetcher=None, limit=None, workers=4, job_id=None, refresh=False):
    items = []
    for table in ('facts', 'voices'):
        sql = f'SELECT * FROM {table} WHERE url IS NOT NULL AND quote IS NOT NULL'
        if pending:
            sql += " AND verification IN ('unverified','fetch_failed')"
        args = ()
        if job_id:
            if table == 'facts':
                sql += ' AND id IN (SELECT fact_id FROM job_facts WHERE job_id=?)'
            else:
                sql += ' AND origin=?'
            args = (job_id,)
        for row in db.execute(sql, args):
            items.append((table, dict(row)))
    if limit:
        items = items[:limit]
    locks, guard = {}, threading.Lock()

    def task(entry):
        table, row = entry
        domain = urlparse(row['url']).netloc
        with guard:
            lock = locks.setdefault(domain, threading.Lock())
        with lock:
            status = verify_item(row, fetcher, refresh=refresh)
        return table, row['id'], status

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for table, rid, status in pool.map(task, items):
            if status == 'fetch_failed' and db.execute(f'SELECT verification FROM {table} WHERE id=?', (rid,)).fetchone()[0] in GOOD:
                db.execute(f'UPDATE {table} SET fetch_failed_at=? WHERE id=?', (now(), rid))
            else:
                db.execute(f'UPDATE {table} SET verification=?,verified_at=?,fetch_failed_at=NULL WHERE id=?', (status, now(), rid))
    db.commit()
    return len(items)


def recheck(db, older_than=30, fetcher=None, workers=4):
    """Refresh old sources while preserving a prior good verification if fetching fails."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than)).isoformat(timespec='seconds')
    selected = []
    for table in ('facts', 'voices'):
        selected.extend((table, dict(r)) for r in db.execute(
            f"SELECT * FROM {table} WHERE url LIKE 'http%' AND quote IS NOT NULL "
            "AND (verified_at IS NULL OR verified_at<?)", (cutoff,)))
    for table, item in selected:
        status = verify_item(item, fetcher=fetcher, refresh=True)
        if status == 'fetch_failed' and item['verification'] in GOOD:
            db.execute(f'UPDATE {table} SET fetch_failed_at=? WHERE id=?', (now(), item['id']))
        else:
            db.execute(f'UPDATE {table} SET verification=?,verified_at=?,fetch_failed_at=NULL WHERE id=?',
                       (status, now(), item['id']))
    db.commit()
    return len(selected)


YEAR_NOT_FOLLOWED = (r'\s*(%|por ciento|d[oó]lares|pesos|yuanes|euros|wones|reales|usd|robots?|unidades|millones|mil\b|'
                     r'personas|empleados|clientes|hospitales|km|kil[oó]metros|horas|entregas|patentes|citas|veces)')


def unsupported_numbers(text, facts):
    """Numbers in a generated text that no cited fact supports."""
    citations = re.compile(r'\[(?:[fe]\d+)(?:\s*[,;]\s*[fe]\d+)*\]')
    cited = {int(x) for group in citations.findall(text)
             for x in re.findall(r'f(\d+)', group)}
    support = set()
    for f in facts:
        if f['id'] in cited:
            support.update(_candidates(f.get('value'), f.get('unit')))
            support.update(amounts(f.get('quote') or '', strict=True))
            # Claims are agent-authored and cannot independently support new numbers.
    scrub = citations.sub('', text)
    bad = []
    low = scrub.casefold()
    for m in AMOUNT.finditer(low):
        n = _to_float(m.group(1))
        if n is None:
            continue
        if 1900 <= n <= 2100 and float(n).is_integer() and re.fullmatch(r'\d{4}', m.group(1)) and not m.group(2) \
                and not re.match(YEAR_NOT_FOLLOWED, low[m.end(1):]):
            continue  # a year ("en 2025"); "2,000 robots" or "2000 unidades" is still a quantity
        before = low[m.start() - 1] if m.start() else ' '
        after = low[m.end(1)] if m.end(1) < len(low) else ' '
        if before.isalpha() or before in '-_' or (after.isalpha() and not m.group(2)):
            continue  # part of a model or product name: Go2, LIG Nex1, X30, RBQ-3
        prev_word = re.search(r'([A-Za-zÁÉÍÓÚÑáéíóúñ]+)\s+$', scrub[:m.start()])
        if n < 10 and float(n).is_integer() and not m.group(2) and prev_word and prev_word.group(1)[0].isupper() \
                and not re.match(r'\s*(%|por ciento|años?|meses|días|unidades|robots|veces|millones)', low[m.end():]):
            continue  # a generation number after a product name: CyberDog 2, Walker S 2
        scaled = amounts(m.group(0), strict=True)
        if not any(_close(a, s) or _close(s, a) for a in scaled for s in support):
            bad.append(m.group(0).strip())
    return bad
