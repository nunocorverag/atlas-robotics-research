"""Verify margin records: fetch each URL, extract text, check the verbatim quote and numbers appear."""
import hashlib, json, glob, os, re, subprocess, sys, unicodedata

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'followup')
CACHE = os.path.join(os.path.expanduser('~'), '.cache', 'atlas_followup')
os.makedirs(CACHE, exist_ok=True)  # downloaded filings stay outside the repo
UA = 'Mozilla/5.0 (X11; Linux x86_64) research-check'


def fetch(url):
    key = hashlib.sha1(url.encode()).hexdigest()[:16]
    txt = os.path.join(CACHE, key + '.txt')
    if os.path.exists(txt):
        return open(txt, errors='ignore').read()
    raw = os.path.join(CACHE, key + '.raw')
    for u in (url, 'https://r.jina.ai/' + url):
        r = subprocess.run(['curl', '-sL', '-m', '60', '-A', UA, '-o', raw, '-w', '%{http_code} %{content_type}', u],
                           capture_output=True, text=True)
        code = r.stdout.split(' ')[0]
        if code == '200' and os.path.getsize(raw) > 500:
            break
    else:
        return ''
    head = open(raw, 'rb').read(5)
    if head.startswith(b'%PDF'):
        subprocess.run(['pdftotext', '-layout', raw, txt])
    else:
        html = open(raw, errors='ignore').read()
        html = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', html, flags=re.S)
        text = re.sub(r'<[^>]+>', ' ', html)
        open(txt, 'w').write(text)
    return open(txt, errors='ignore').read() if os.path.exists(txt) else ''


def norm(s):
    s = unicodedata.normalize('NFKC', s or '')
    s = s.replace(' ', ' ')
    return re.sub(r'\s+', '', s).lower()


def main():
    files = sorted(glob.glob(os.path.join(HERE, 'gross_margins_primary_*.json')))
    out = []
    for f in files:
        for rec in json.load(open(f))['records']:
            url, quote = rec.get('url'), rec.get('quote')
            status = 'no_quote'
            if url and quote:
                text = fetch(url)
                if not text:
                    status = 'fetch_failed'
                elif norm(quote) in norm(text):
                    status = 'quote_found'
                else:
                    nums = re.findall(r'-?\d[\d,\.]*\d|\d', quote)
                    big = [n for n in nums if len(n.replace(',', '').replace('.', '')) >= 3]
                    hits = [n for n in big if norm(n) in norm(text)]
                    status = 'numbers_on_page' if big and len(hits) == len(big) else 'not_found'
            rec['verify'] = status
            rec['_file'] = os.path.basename(f)
            out.append(rec)
            print(f"{status:16} {rec.get('company')} {rec.get('fiscal_year')} {rec.get('gross_margin_pct')}", flush=True)


if __name__ == '__main__':
    main()
