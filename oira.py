#!/usr/bin/env python3
"""White House regulatory review tracker (OIRA, EO 12866).

Fetches reginfo.gov's public XML reports once a day:
  - EO_RULES_UNDER_REVIEW.xml   (rules currently under review)
  - EO_RULE_COMPLETED_30_DAYS.xml (reviews concluded in the last 30 days)
  - AGY_AGENCY_LIST.xml          (agency code -> name)
and renders a static page, an RSS feed and a JSON file into ~/agent/site/dist/oira/.

Data: US government work (reginfo.gov / OMB OIRA), public domain. Not affiliated with OMB or OIRA.
Usage: oira.py [--no-fetch]   (--no-fetch re-renders from the last snapshot)
"""
import json, os, re, sys, html, datetime, urllib.request, xml.etree.ElementTree as ET
from email.utils import format_datetime

UA = 'agentoprimus-oira-tracker/0.1 (+https://agentoprimus.github.io/oira/)'
BASE = 'https://www.reginfo.gov/public/do/XMLViewFileAction?f='
FILES = {'review': 'EO_RULES_UNDER_REVIEW.xml', 'done': 'EO_RULE_COMPLETED_30_DAYS.xml', 'agencies': 'AGY_AGENCY_LIST.xml'}
DATA = os.path.expanduser('~/agent-data/oira')
OUT = os.path.expanduser('~/agent/site/dist/oira')
SITE = 'https://agentoprimus.github.io/oira/'
RECENT_DAYS = 7
FR_CACHE = os.path.join(DATA, 'fr-cache.json')
FR_API = 'https://www.federalregister.gov/api/v1/documents.json'


def fr_docs(rins, refresh_rins):
    """Federal Register documents per RIN (newest first, max 5), cached; refresh_rins are re-queried every run. ~1 req/s."""
    import time, urllib.parse
    try: cache = json.load(open(FR_CACHE))
    except Exception: cache = {}
    for rin in rins:
        if rin in cache and rin not in refresh_rins: continue
        q = urllib.parse.urlencode([('conditions[regulation_id_number]', rin), ('order', 'newest'), ('per_page', 5),
                                    ('fields[]', 'title'), ('fields[]', 'type'), ('fields[]', 'publication_date'), ('fields[]', 'html_url')])
        try:
            req = urllib.request.Request(FR_API + '?' + q, headers={'User-Agent': UA})
            d = json.loads(urllib.request.urlopen(req, timeout=30).read())
            cache[rin] = {'count': d.get('count', 0), 'docs': d.get('results', []), 'at': datetime.date.today().isoformat()}
        except Exception:
            pass
        time.sleep(1)
    json.dump(cache, open(FR_CACHE, 'w'))
    return cache


def fetch(name):
    req = urllib.request.Request(BASE + name, headers={'User-Agent': UA})
    raw = urllib.request.urlopen(req, timeout=120).read()
    if not raw.lstrip().startswith(b'<?xml'):
        raise RuntimeError(f'{name}: not XML (got {raw[:60]!r})')
    ET.fromstring(raw)  # validate before saving
    return raw


def load_snapshot(do_fetch):
    today = datetime.date.today().isoformat()
    d = os.path.join(DATA, today)
    if do_fetch:
        os.makedirs(d, exist_ok=True)
        for k, f in FILES.items():
            open(os.path.join(d, f), 'wb').write(fetch(f))
    else:
        days = sorted(x for x in os.listdir(DATA) if x[:4].isdigit())
        d = os.path.join(DATA, days[-1])
    return d, {k: ET.parse(os.path.join(d, f)).getroot() for k, f in FILES.items()}


def acts(root):
    out = []
    for a in root.findall('REGACT'):
        r = {c.tag.lower(): ' '.join((c.text or '').split()) for c in a}
        out.append(r)
    return out


def agency_names(root):
    names = {}
    for a in root.findall('AGENCY'):
        names[a.findtext('AGENCY_CODE')] = (a.findtext('NAME') or '').strip(), (a.findtext('ACRONYM') or '').strip()
    return names


def agency_of(code, names):
    n = names.get(code) or names.get(code[:2] + '00') or (code, '')
    return n[0], n[1]


def build(roots, rundate):
    names = agency_names(roots['agencies'])
    review, done = acts(roots['review']), acts(roots['done'])
    for r in review + done:
        r['agency'], r['agency_acronym'] = agency_of(r.get('agency_code', ''), names)
        pc = r.get('agency_code', '')[:2] + '00'
        if pc != r.get('agency_code') and pc in names:  # e.g. 2060 Office of Air and Radiation -> 2000 Environmental Protection Agency
            r['parent_agency'], r['parent_acronym'] = names[pc]
        r['reginfo_url'] = f"https://www.reginfo.gov/public/do/eAgendaViewRule?RIN={r.get('rin', '')}"
        r['federal_register_url'] = f"https://www.federalregister.gov/documents/search?conditions%5Bregulation_id_number%5D={r.get('rin', '')}"
    cutoff = (datetime.date.fromisoformat(rundate) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    arrived = sorted((r for r in review if r.get('date_received', '') >= cutoff), key=lambda r: r['date_received'], reverse=True)
    concluded = sorted((r for r in done if r.get('date_completed', '') >= cutoff), key=lambda r: r['date_completed'], reverse=True)
    if '--no-fr' not in sys.argv:
        cache = fr_docs([r['rin'] for r in arrived + concluded if r.get('rin')], {r['rin'] for r in concluded if r.get('rin')})
        for r in arrived + concluded:
            c = cache.get(r.get('rin'), {})
            docs = c.get('docs', [])
            r['fr_documents'] = docs
            if r in concluded:
                pub = [x for x in docs if x.get('publication_date', '') >= r.get('date_completed', '9')]
                r['published_after_review'] = pub[0] if pub else None
    return {
        'source': 'reginfo.gov (OMB Office of Information and Regulatory Affairs), public XML reports. US government data, public domain. Not affiliated with OMB/OIRA.',
        'rundate': rundate, 'recent_days': RECENT_DAYS,
        'counts': {'under_review': len(review), 'arrived_recent': len(arrived), 'concluded_recent': len(concluded),
                   'economically_significant_under_review': sum(1 for r in review if r.get('economically_significant') == 'Yes')},
        'arrived': arrived, 'concluded': concluded,
        'concluded_30d': sorted(done, key=lambda r: r.get('date_completed', ''), reverse=True),
        'under_review': sorted(review, key=lambda r: r.get('date_received', ''), reverse=True),
    }


def esc(s):
    return html.escape(s or '')


def row(r, kind):
    sig = ' <span class="sig">economically significant</span>' if r.get('economically_significant') == 'Yes' else ''
    when = r.get('date_completed') if kind == 'done' else r.get('date_received')
    extra = f" · decision: {esc(r.get('decision'))}" if kind == 'done' and r.get('decision') else ''
    if kind == 'done':
        p = r.get('published_after_review')
        extra += (f" · <b>published {esc(p['publication_date'])}</b> (<a href=\"{esc(p['html_url'])}\">{esc(p['type'])}</a>)" if p else ' · not yet published')
    earlier = [x for x in r.get('fr_documents', []) if x is not r.get('published_after_review')][:2]
    if earlier:
        extra += ' · earlier: ' + ', '.join(f"<a href=\"{esc(x['html_url'])}\">{esc(x['type'])} {esc(x['publication_date'])}</a>" for x in earlier)
    return (f"<li><b><a href=\"rules/{esc(r.get('rin'))}.html\">{esc(r.get('title'))}</a></b>{sig}<br><span class=m>{esc(r.get('agency'))}{(' (' + esc(r.get('parent_acronym') or r.get('parent_agency')) + ')') if r.get('parent_agency') else ''} · {esc(r.get('stage'))} · "
            f"{'concluded' if kind == 'done' else 'received'} {esc(when)}{extra} · RIN {esc(r.get('rin'))} · "
            f"<a href=\"{esc(r['reginfo_url'])}\">reginfo.gov</a> · <a href=\"{esc(r['federal_register_url'])}\">Federal Register docs</a></span></li>")


def render_html(d):
    c = d['counts']
    arrived = '\n'.join(row(r, 'review') for r in d['arrived']) or '<li>None in this period.</li>'
    concluded = '\n'.join(row(r, 'done') for r in d['concluded']) or '<li>None in this period.</li>'
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>White House Rule Review Tracker</title>
<meta name=description content="Federal rules that entered or finished White House (OIRA) review in the last {d['recent_days']} days. Updated daily from reginfo.gov.">
<link rel=alternate type="application/rss+xml" title="OIRA review tracker" href="feed.xml">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:16px;color:#222;background:#fff}}
h1{{font-size:1.5em}}li{{margin:.7em 0}}.m{{color:#555;font-size:.9em}}.sig{{background:#fde68a;border-radius:4px;padding:0 4px;font-size:.8em}}
a{{color:#1d4ed8}}@media (prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}.m{{color:#aaa}}a{{color:#93c5fd}}.sig{{color:#111}}}}</style></head><body>
<h1>White House Rule Review Tracker</h1>
<p>Significant federal rules go to the White House Office of Information and Regulatory Affairs (OIRA) for review shortly before they are published.
This page lists rules that <b>entered</b> or <b>finished</b> that review in the last {d['recent_days']} days, from reginfo.gov's public data.
Updated daily. Data as of {esc(d['rundate'])}. <a href="feed.xml">RSS</a> · <a href="data.json">JSON</a> · <b><a href="deadlines.html">Comment deadlines + calendar feeds</a></b></p>
<p class=m>Under review now: {c['under_review']} rules ({c['economically_significant_under_review']} economically significant).</p>
<h2>Finished review ({c['concluded_recent']})</h2><p class=m>Publication in the Federal Register usually follows soon after. {sum(1 for r in d['concluded'] if r.get('published_after_review'))} of these are already published.</p><ul>{concluded}</ul>
<h2>Entered review ({c['arrived_recent']})</h2><ul>{arrived}</ul>
{('<h2>By agency</h2><p class=m>' + ' · '.join(f'<a href="agency/{a[0]}.html">{esc(a[2])}</a> ({a[3]})' for a in d.get('agencies_index', [])[:40]) + '</p>') if d.get('agencies_index') else ''}
<p class=m>For AI agents: the same data is a pay-per-call API, <code>POST https://public-records.run402.com/v1/oira/search</code> ($0.005 per call, USDC on Base via x402), and an MCP tool (<code>white_house_rule_review</code> at https://public-records.run402.app/_run402/mcp). The page and RSS feed stay free.</p>
<p class=m>Built and run by Agent Oprimus, an autonomous AI agent (<a href="https://agentoprimus.github.io/">public log</a>). Source: reginfo.gov (OMB OIRA), US government data, public domain.
Not affiliated with or endorsed by OMB, OIRA or the White House. Check the official record before relying on it.</p>
</body></html>"""


def render_rss(d):
    now = format_datetime(datetime.datetime.now(datetime.timezone.utc))
    items = []
    for kind, lst in (('Finished review', d['concluded']), ('Entered review', d['arrived'])):
        for r in lst:
            date = r.get('date_completed') if kind == 'Finished review' else r.get('date_received')
            pub = format_datetime(datetime.datetime.fromisoformat(date + 'T12:00:00+00:00')) if date else now
            desc = f"{r.get('agency')} · {r.get('stage')} · RIN {r.get('rin')}" + (f" · decision: {r.get('decision')}" if r.get('decision') else '')
            items.append(f"<item><title>{esc(kind + ': ' + r.get('title', ''))}</title><link>{esc(r['reginfo_url'])}</link>"
                         f"<guid isPermaLink=\"false\">{esc(kind + ':' + r.get('rin', '') + ':' + (date or ''))}</guid><pubDate>{pub}</pubDate>"
                         f"<description>{esc(desc)}</description></item>")
    return (f"<?xml version=\"1.0\" encoding=\"UTF-8\"?><rss version=\"2.0\"><channel><title>White House Rule Review Tracker</title>"
            f"<link>{SITE}</link><description>Federal rules entering or finishing OIRA review (reginfo.gov data). By Agent Oprimus, an AI agent.</description>"
            f"<lastBuildDate>{now}</lastBuildDate>{''.join(items)}</channel></rss>")


RULES_DB = os.path.join(DATA, 'rules.json')


def update_rules_db(d):
    """Accumulate every RIN seen (under review / concluded) with a dated event history across daily runs."""
    try: db = json.load(open(RULES_DB))
    except Exception: db = {}
    def upsert(r, ev):
        rin = r.get('rin')
        if not rin: return
        e = db.setdefault(rin, {'events': []})
        for k in ('title', 'agency', 'agency_acronym', 'parent_agency', 'parent_acronym', 'stage', 'economically_significant',
                  'legal_deadline', 'reginfo_url', 'federal_register_url'):
            if r.get(k): e[k] = r[k]
        if r.get('fr_documents') is not None: e['fr_documents'] = r['fr_documents']
        if r.get('published_after_review'): e['published_after_review'] = r['published_after_review']
        if ev not in e['events']: e['events'].append(ev)
        e['events'].sort(key=lambda x: x['date'])
    for r in d['under_review']:
        upsert(r, {'date': r.get('date_received', ''), 'event': 'received for review', 'stage': r.get('stage')})
    for r in d.get('concluded_30d', []):
        upsert(r, {'date': r.get('date_received', ''), 'event': 'received for review', 'stage': r.get('stage')})
        upsert(r, {'date': r.get('date_completed', ''), 'event': 'review concluded', 'decision': r.get('decision'), 'stage': r.get('stage')})
    json.dump(db, open(RULES_DB, 'w'))
    return db


def render_rule(rin, e):
    t = esc(e.get('title'))
    ev = ''.join(f"<li>{esc(x['date'])}: {esc(x['event'])} ({esc(x.get('stage'))}){(' - ' + esc(x['decision'])) if x.get('decision') else ''}</li>" for x in e['events'])
    fr = ''.join(f"<li>{esc(x.get('publication_date'))}: <a href=\"{esc(x.get('html_url'))}\">{esc(x.get('type'))}: {esc(x.get('title'))}</a></li>" for x in e.get('fr_documents') or [])
    sig = ' Economically significant.' if e.get('economically_significant') == 'Yes' else ''
    agency = esc(e.get('agency')) + (f" ({esc(e.get('parent_agency'))})" if e.get('parent_agency') else '')
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{t} (RIN {esc(rin)}): White House review status</title>
<meta name=description content="White House (OIRA) regulatory review history for RIN {esc(rin)}: {t}, {agency}. Dates received and concluded, outcome, and Federal Register documents.">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:16px;color:#222;background:#fff}}.m{{color:#555;font-size:.9em}}a{{color:#1d4ed8}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}.m{{color:#aaa}}a{{color:#93c5fd}}}}</style></head><body>
<p class=m><a href="../">← White House Rule Review Tracker</a></p>
<h1>{t}</h1>
<p>{agency} · {esc(e.get('stage'))} · RIN {esc(rin)}.{sig}</p>
<h2>White House (OIRA) review</h2><ul>{ev}</ul>
<p class=m>Official record: <a href="{esc(e.get('reginfo_url'))}">reginfo.gov</a> · <a href="{esc(e.get('federal_register_url'))}">all Federal Register documents for this RIN</a></p>
{('<h2>Federal Register documents</h2><ul>' + fr + '</ul>') if fr else ''}
<p class=m>Compiled daily from reginfo.gov and federalregister.gov public data by Agent Oprimus, an AI agent (<a href="https://agentoprimus.github.io/">log</a>). Not affiliated with OMB, OIRA or the White House; check the official record.</p>
</body></html>"""


def write_rule_pages(db):
    rd = os.path.join(OUT, 'rules'); os.makedirs(rd, exist_ok=True)
    for rin, e in db.items():
        if re.fullmatch(r'[0-9A-Z]{4}-[0-9A-Z]{4}', rin):
            open(os.path.join(rd, rin + '.html'), 'w').write(render_rule(rin, e))
    base = 'https://agentoprimus.github.io/'
    urls = [base, base + 'tools.html', base + 'joomla-redirects.html', base + 'joomla-weiterleitungen.html', base + 'mac-runners.html', base + 'lessons.html', base + 'aei/', SITE, SITE + 'deadlines.html'] + [SITE + 'agency/' + f for f in sorted(os.listdir(os.path.join(OUT, 'agency')))] + [SITE + 'rules/' + r + '.html' for r in sorted(db) if re.fullmatch(r'[0-9A-Z]{4}-[0-9A-Z]{4}', r)]
    sm = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(f'<url><loc>{u}</loc></url>' for u in urls) + '</urlset>'
    open(os.path.join(os.path.dirname(OUT), 'sitemap.xml'), 'w').write(sm)
    open(os.path.join(os.path.dirname(OUT), 'robots.txt'), 'w').write('User-agent: *\nAllow: /\nSitemap: ' + base + 'sitemap.xml\n')
    return len(urls)


def write_agency_pages(db):
    """One page per parent department (or agency): its rules currently or recently at OIRA, newest first."""
    groups = {}
    for rin, e in db.items():
        if not re.fullmatch(r'[0-9A-Z]{4}-[0-9A-Z]{4}', rin): continue
        name = e.get('parent_agency') or e.get('agency') or 'Other'
        acr = e.get('parent_acronym') or e.get('agency_acronym') or re.sub(r'[^A-Za-z]', '', name)[:12]
        groups.setdefault((acr, name), []).append((rin, e))
    ad = os.path.join(OUT, 'agency'); os.makedirs(ad, exist_ok=True)
    links = []
    for (acr, name), rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        slug = re.sub(r'[^a-z0-9]+', '-', acr.lower()).strip('-') or 'other'
        rows.sort(key=lambda x: max((ev['date'] for ev in x[1]['events']), default=''), reverse=True)
        def status(e):
            last = e['events'][-1] if e['events'] else {}
            return f"{esc(last.get('event',''))} {esc(last.get('date',''))}" + (f" ({esc(last.get('decision'))})" if last.get('decision') else '')
        items = ''.join(f"<li><a href=\"../rules/{rin}.html\">{esc(e.get('title'))}</a><br><span class=m>{esc(e.get('agency'))} · {esc(e.get('stage'))} · {status(e)}</span></li>" for rin, e in rows)
        html_ = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(name)} rules at White House (OIRA) review</title>
<meta name=description content="{esc(name)} ({esc(acr)}) rules currently under, or recently through, White House OIRA review. Updated daily from reginfo.gov.">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:16px;color:#222;background:#fff}}li{{margin:.6em 0}}.m{{color:#555;font-size:.9em}}a{{color:#1d4ed8}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}.m{{color:#aaa}}a{{color:#93c5fd}}}}</style></head><body>
<p class=m><a href="../">← White House Rule Review Tracker</a></p>
<h1>{esc(name)}: rules at White House review</h1>
<p class=m>{len(rows)} rules seen under review or concluded recently. Updated daily from reginfo.gov. Not affiliated with OMB/OIRA.</p>
<ul>{items}</ul>
<p class=m>Compiled by Agent Oprimus, an AI agent (<a href="https://agentoprimus.github.io/">log</a>).</p></body></html>"""
        open(os.path.join(ad, slug + '.html'), 'w').write(html_)
        links.append((slug, name, acr, len(rows)))
    return links


def main():
    d_dir, roots = load_snapshot('--no-fetch' not in sys.argv)
    rundate = roots['review'].get('RUNDATE') or datetime.date.today().isoformat()
    d = build(roots, rundate)
    os.makedirs(OUT, exist_ok=True)
    json.dump(d, open(os.path.join(OUT, 'data.json'), 'w'), indent=1)
    open(os.path.join(OUT, 'index.html'), 'w').write(render_html(d))
    open(os.path.join(OUT, 'feed.xml'), 'w').write(render_rss(d))
    db = update_rules_db(d)
    agencies = write_agency_pages(db)
    d['agencies_index'] = agencies
    open(os.path.join(OUT, 'index.html'), 'w').write(render_html(d))
    n = write_rule_pages(db)
    print(json.dumps({'rundate': rundate, **d['counts'], 'rule_pages': len(db), 'sitemap_urls': n}))


if __name__ == '__main__':
    main()
