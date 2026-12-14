"""Builds index.html from live Google News RSS. Runs in GitHub Actions (free, no API key).
No network here in this sandbox -> falls back to a small bundled sample so the template can be tested.
"""
import json, re, sys, time, urllib.request, xml.etree.ElementTree as ET
from html import unescape

TOPICS = [('pol','politics','राजनीति'),('biz','business','कारोबार'),('spo','sports','खेल'),
          ('sci','technology','विज्ञान तकनीक'),('edu','education','शिक्षा'),('ent','entertainment','मनोरंजन')]
REGIONS = [('india','India','भारत','IN'),('world','world','दुनिया','US')]
CAP_PER_FEED = 20   # per region+topic+lang feed; combined (2 regions x 2 langs) -> up to ~80/topic, near the 100 target

def feed_url(q, lang, gl):
    hl = 'hi-IN' if lang == 'hi' else 'en-IN'
    ceid = f'{gl}:{"hi" if lang=="hi" else "en"}'
    from urllib.parse import quote
    return f'https://news.google.com/rss/search?q={quote(q)}&hl={hl}&gl={gl}&ceid={ceid}'

def fetch(url, timeout=10):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def parse(xml_bytes, region, cat, lang, cap):
    out = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return out
    for item in root.findall('.//item')[:cap]:
        title = (item.findtext('title') or '').strip()
        link = (item.findtext('link') or '').strip()
        src_el = item.find('source')
        src = (src_el.text or '').strip() if src_el is not None else ''
        if not src and ' - ' in title:
            title, src = title.rsplit(' - ', 1)
        title = unescape(re.sub(r'\s+', ' ', title)).strip()
        if title and link:
            out.append({'region': region, 'cat': cat, 'art': cat, 'lang': lang,
                        'title': title, 'src': src or 'News', 'url': link})
    return out

def dedup(items):
    seen, out = set(), []
    for n in items:
        k = re.sub(r'[^a-z0-9]', '', n['title'].lower())[:45]
        if k and k not in seen:
            seen.add(k); out.append(n)
    return out

def build_live():
    all_items = []
    ok = 0
    for cat, q_en, q_hi in TOPICS:
        for region, r_en, r_hi, gl in REGIONS:
            for lang, q in (('en', f'{r_en} {q_en}'), ('hi', f'{r_hi} {q_hi}')):
                try:
                    xml_bytes = fetch(feed_url(q, lang, gl))
                    got = parse(xml_bytes, region, cat, lang, CAP_PER_FEED)
                    all_items.extend(got)
                    if got: ok += 1
                    time.sleep(0.3)
                except Exception as e:
                    print(f'  feed failed ({region}/{cat}/{lang}): {e}', file=sys.stderr)
    if ok < 8:   # most feeds failed -> don't publish a near-empty page
        print(f'Only {ok} feeds returned data; aborting build.', file=sys.stderr)
        sys.exit(1)
    by_cat = {}
    for n in all_items:
        by_cat.setdefault(n['cat'], []).append(n)
    final = []
    for cat, items in by_cat.items():
        items = dedup(items)[:100]
        final.extend(items)
    for i, n in enumerate(final):
        n['id'] = i
    for i, cat, _, _ in [(i, t[0], None, None) for i, t in enumerate(TOPICS)]:
        first = next((n for n in final if n['cat'] == cat), None)
        if first: first['top'] = i + 1
    return final

def build_sample():
    """Used only when this sandbox has no internet. Converts the existing 62 bilingual
    pairs into the new single-language schema so the template can be tested end to end."""
    import os
    base = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, base)
    old = open(base + '/index.html', encoding='utf-8').read()
    m = re.search(r'const DATA=(\[.*?\]);\n', old)
    old_data = json.loads(m.group(1))
    out, i = [], 0
    for n in old_data:
        for lang in ('en', 'hi'):
            out.append({'region': n['region'], 'cat': n['cat'], 'art': n['art'], 'lang': lang,
                        'title': n[lang], 'src': n['src'], 'url': n['url'], 'id': i,
                        **({'top': n['top']} if n.get('top') and lang == 'en' else {})})
            i += 1
    return out

if __name__ == '__main__':
    try:
        urllib.request.urlopen('https://news.google.com', timeout=4)
        data = build_live()
        print(f'Fetched {len(data)} live stories.')
    except Exception as e:
        print(f'No live network here ({e}); using local sample data for a dry run.', file=sys.stderr)
        data = build_sample()
        print(f'Sample: {len(data)} stories.')
    tpl = open('template.html', encoding='utf-8').read()
    marker = re.search(r'const DATA=.*?;\n', tpl)
    html = tpl[:marker.start()] + 'const DATA=' + json.dumps(data, ensure_ascii=False) + ';\n' + tpl[marker.end():]
    open('index.html', 'w', encoding='utf-8').write(html)
    print('Wrote index.html')
