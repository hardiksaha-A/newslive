"""Builds index.html from live Google News RSS (GitHub Actions: free, no API key).

    python3 fetch_news.py            live build; exits non-zero on bad/stale data
    python3 fetch_news.py --sample   offline demo data (local testing only)
"""
import json, os, re, sys, time, unicodedata, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

TOPICS = [('pol', 'politics', 'राजनीति'), ('biz', 'business', 'कारोबार'), ('spo', 'sports', 'खेल'),
          ('sci', 'technology', 'विज्ञान तकनीक'), ('edu', 'education', 'शिक्षा'), ('ent', 'entertainment', 'मनोरंजन')]
REGIONS = [('india', 'India', 'भारत'), ('world', 'world', 'दुनिया')]
CAP_PER_FEED = 25        # per region+topic+language feed
MAX_PER_TOPIC = 100
WINDOW = 'when:2d'       # only stories from the last 2 days
MIN_OK_FEEDS = 12        # of 24; below this the build fails instead of publishing a thin page
MAX_AGE_H = 72           # newest story older than this -> build fails (stale source)
RETRIES = 3

def feed_url(q, lang, region):
    if lang == 'hi':
        hl, gl, ceid = 'hi', 'IN', 'IN:hi'          # Google has no US Hindi edition
    elif region == 'world':
        hl, gl, ceid = 'en-US', 'US', 'US:en'
    else:
        hl, gl, ceid = 'en-IN', 'IN', 'IN:en'
    return f'https://news.google.com/rss/search?q={quote(q + " " + WINDOW)}&hl={hl}&gl={gl}&ceid={ceid}'

def fetch(url, timeout=15):
    err = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(1.5 * (attempt + 1))
    raise err

def iso(pub):
    try:
        d = parsedate_to_datetime(pub)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except Exception:
        return ''

def parse(xml_bytes, region, cat, lang, cap):
    out = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return out
    for item in root.findall('.//item')[:cap]:
        title = re.sub(r'\s+', ' ', item.findtext('title') or '').strip()
        link = (item.findtext('link') or '').strip()
        src_el = item.find('source')
        src = (src_el.text or '').strip() if src_el is not None else ''
        if src and title.endswith(' - ' + src):          # Google appends " - Source" to the title
            title = title[:-len(src) - 3].rstrip()
        elif not src and ' - ' in title:
            title, src = title.rsplit(' - ', 1)
        if not (title and re.match(r'https?://', link)):
            continue
        out.append({'region': region, 'cat': cat, 'art': cat, 'lang': lang, 'title': title,
                    'src': src or 'News', 'url': link, 'ts': iso(item.findtext('pubDate') or '')})
    return out

def norm_key(title):
    """Language-safe key: keeps letters/marks/digits of ANY script (old [^a-z0-9] erased all Hindi)."""
    return ''.join(c for c in title.casefold() if unicodedata.category(c)[0] in 'LMN')[:60]

def dedup(items):
    seen_t, seen_u, out = set(), set(), []
    for n in items:
        k = norm_key(n['title'])
        if not k or k in seen_t or n['url'] in seen_u:
            continue
        seen_t.add(k); seen_u.add(n['url']); out.append(n)
    return out

def build_live(fetcher=fetch, pause=0.3):
    all_items, ok, total = [], 0, 0
    for cat, q_en, q_hi in TOPICS:
        for region, r_en, r_hi in REGIONS:
            for lang, q in (('en', f'{r_en} {q_en}'), ('hi', f'{r_hi} {q_hi}')):
                total += 1
                try:
                    got = parse(fetcher(feed_url(q, lang, region)), region, cat, lang, CAP_PER_FEED)
                    all_items.extend(got)
                    ok += bool(got)
                    if not got:
                        print(f'  empty feed ({region}/{cat}/{lang})', file=sys.stderr)
                except Exception as e:
                    print(f'  feed failed ({region}/{cat}/{lang}): {e}', file=sys.stderr)
                time.sleep(pause)
    print(f'{ok}/{total} feeds returned stories.')
    if ok < MIN_OK_FEEDS:
        sys.exit(f'Only {ok}/{total} feeds returned data; aborting so the last good site stays live.')
    return finalize(all_items)

def finalize(all_items):
    by_cat = {}
    for n in all_items:
        by_cat.setdefault(n['cat'], []).append(n)
    final = []
    for cat, items in by_cat.items():
        items.sort(key=lambda n: n['ts'], reverse=True)          # newest first ('' sorts last)
        items = dedup(items)[:MAX_PER_TOPIC]
        items[0]['top'] = [t[0] for t in TOPICS].index(cat) + 1  # newest story of each topic = top story
        final.extend(items)
    final.sort(key=lambda n: n['ts'], reverse=True)              # one global newest-first feed
    for i, n in enumerate(final):
        n['id'] = i
    newest = final[0]['ts'] if final else ''
    if not newest:
        sys.exit('No story has a publish time; aborting.')
    age = datetime.now(timezone.utc) - datetime.strptime(newest, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    if age > timedelta(hours=MAX_AGE_H):
        sys.exit(f'Newest story is {age} old; source looks stale. Aborting.')
    langs = {l: sum(1 for n in final if n['lang'] == l) for l in ('en', 'hi')}
    missing = [l for l, c in langs.items() if not c] + [t[0] for t in TOPICS if t[0] not in by_cat]
    if missing:
        sys.exit(f'Missing coverage for {missing}; aborting so the last good site stays live.')
    print(f'{len(final)} stories (en {langs["en"]}, hi {langs["hi"]}); newest {newest}.')
    return final

def build_sample():
    """Offline demo data for local template testing only (never used in CI)."""
    now = datetime.now(timezone.utc)
    out = []
    for i, (cat, q_en, q_hi) in enumerate(TOPICS):
        for j in range(8):
            for lang, q in (('en', q_en), ('hi', q_hi)):
                out.append({'region': 'india' if j % 2 else 'world', 'cat': cat, 'art': cat, 'lang': lang,
                            'title': f'{q.title()} sample headline {j + 1}', 'src': 'Sample News',
                            'url': f'https://example.com/{cat}/{lang}/{j}',
                            'ts': (now - timedelta(minutes=17 * (i * 16 + j * 2))).strftime('%Y-%m-%dT%H:%M:%SZ')})
    return finalize(out)

def js(v):
    return json.dumps(v, ensure_ascii=False).replace('</', '<\\/')   # a headline can't close the <script>

def make_meta(data, built):
    """Version = build date + GitHub run number (e.g. 2026.12.15.42); sha = commit that was built."""
    run = os.environ.get('GITHUB_RUN_NUMBER', 'local')
    return {'v': f"{built[:10].replace('-', '.')}.{run}", 'sha': os.environ.get('GITHUB_SHA', '')[:7],
            'built': built, 'stories': len(data)}

def render(data, built):
    meta = make_meta(data, built)
    open('version.json', 'w', encoding='utf-8').write(json.dumps(meta, indent=1) + '\n')
    tpl = open('template.html', encoding='utf-8').read()
    for name, val in (('DATA', data), ('BUILT', built), ('VERSION', meta)):
        pat = re.compile(r'const ' + name + r'=.*?;\n')
        m = pat.search(tpl)
        if not m:
            sys.exit(f'template.html has no "const {name}=...;" line')
        tpl = tpl[:m.start()] + f'const {name}=' + js(val) + ';\n' + tpl[m.end():]
    open('index.html', 'w', encoding='utf-8').write(tpl)

if __name__ == '__main__':
    data = build_sample() if '--sample' in sys.argv else build_live()
    render(data, datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    print('Wrote index.html + version.json')
