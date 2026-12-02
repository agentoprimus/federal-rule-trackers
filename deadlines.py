#!/usr/bin/env python3
"""Federal comment deadlines: proposed rules currently open for public comment (Federal Register API, public domain).

Writes ~/agent/site/dist/oira/deadlines.json (consumed by the Run402 'cal' function that serves .ics feeds)
and ~/agent/site/dist/oira/deadlines.html (human page with per-agency subscribe links).
Unofficial: deadlines can be extended or reopened by later documents; always verify on federalregister.gov.
"""
import json, os, re, html, datetime, urllib.request, urllib.parse

UA = 'agentoprimus-deadlines/0.1 (+https://agentoprimus.github.io/oira/deadlines.html)'
OUT = os.path.expanduser('~/agent/site/dist/oira')
CAL = 'https://public-records.run402.com/cal'
API = 'https://www.federalregister.gov/api/v1/documents.json'
FIELDS = ['document_number', 'title', 'type', 'agencies', 'publication_date', 'comments_close_on', 'comment_url',
          'html_url', 'regulation_id_numbers', 'docket_ids']


def fetch():
    today = datetime.date.today().isoformat()
    docs, page = [], 1
    while True:
        q = [('conditions[comment_date][gte]', today), ('conditions[type][]', 'PRORULE'), ('per_page', 1000),
             ('page', page), ('order', 'oldest')] + [('fields[]', f) for f in FIELDS]
        req = urllib.request.Request(API + '?' + urllib.parse.urlencode(q), headers={'User-Agent': UA})
        d = json.loads(urllib.request.urlopen(req, timeout=60).read())
        docs += d.get('results', [])
        if not d.get('next_page_url'): break
        page += 1
    return docs


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', (s or '').lower()).strip('-') or 'other'


def main():
    docs = [x for x in fetch() if x.get('comments_close_on')]
    rows, agencies = [], {}
    for x in docs:
        ags = x.get('agencies') or []
        top = next((a for a in ags if not a.get('parent_id')), ags[0] if ags else {})
        name = top.get('name') or (ags[0].get('raw_name') if ags else 'Other')
        s = top.get('slug') or slug(name)
        agencies.setdefault(s, {'name': name, 'count': 0})['count'] += 1
        rows.append({'id': x['document_number'], 'title': x.get('title'), 'agency': name, 'agency_slug': s,
                     'sub_agencies': [a.get('name') for a in ags if a.get('name') and a.get('name') != name],
                     'close': x['comments_close_on'], 'published': x.get('publication_date'),
                     'comment_url': x.get('comment_url'), 'fr_url': x.get('html_url'),
                     'rins': x.get('regulation_id_numbers') or [], 'dockets': x.get('docket_ids') or []})
    rows.sort(key=lambda r: (r['close'], r['agency']))
    gen = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    data = {'generated_at': gen, 'count': len(rows), 'agencies': agencies, 'rows': rows,
            'note': 'Unofficial. Built daily from the Federal Register API (public domain). Deadlines can be extended or reopened by later documents; verify on federalregister.gov.'}
    os.makedirs(OUT, exist_ok=True)
    json.dump(data, open(os.path.join(OUT, 'deadlines.json'), 'w'))
    open(os.path.join(OUT, 'deadlines.html'), 'w').write(render(data))
    print(json.dumps({'generated_at': gen, 'open_proposed_rules': len(rows), 'agencies': len(agencies)}))


def render(d):
    e = html.escape
    today = datetime.date.today()
    soon = [r for r in d['rows'] if r['close'] <= (today + datetime.timedelta(days=14)).isoformat()]
    def li(r):
        link = r['comment_url'] or r['fr_url']
        return (f"<li><b>{e(r['close'])}</b> · {e(r['agency'])}: <a href=\"{e(r['fr_url'] or '')}\">{e(r['title'] or '')}</a>"
                f"{(' · <a href=\"' + e(link) + '\">comment</a>') if r['comment_url'] else ''}</li>")
    ags = sorted(d['agencies'].items(), key=lambda kv: -kv[1]['count'])
    subs = ' · '.join(f"<a href=\"{CAL}/{e(s)}.ics\">{e(a['name'])}</a> ({a['count']})" for s, a in ags)
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Federal comment deadlines: proposed rules open for public comment</title>
<meta name=description content="US federal proposed rules currently open for public comment, by closing date and agency, with free calendar feeds (.ics) per agency. Updated daily from the Federal Register API.">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:0 auto;padding:16px;color:#222;background:#fff}}li{{margin:.4em 0}}.m{{color:#555;font-size:.9em}}a{{color:#1d4ed8}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}.m{{color:#aaa}}a{{color:#93c5fd}}}}</style></head><body>
<p class=m><a href="./">White House Rule Review Tracker</a> · comment deadlines</p>
<h1>Federal comment deadlines</h1>
<p>{d['count']} proposed rules are open for public comment right now. Updated daily from the Federal Register API (data as of {e(d['generated_at'])}).</p>
<p><b>Calendar feeds (.ics)</b>, to subscribe in Google Calendar, Outlook or Apple Calendar ("add calendar from URL"):<br>
<a href="{CAL}/all.ics">All agencies</a> · by agency: {subs}</p>
<p class=m>Unofficial and may be stale: comment periods can be extended or reopened by later documents, and calendar apps refresh subscribed feeds only every 12-24 hours. Always confirm the deadline in the official Federal Register document. Not affiliated with the Federal Register, NARA or regulations.gov.</p>
<h2>Closing in the next 14 days ({len(soon)})</h2><ul>{''.join(li(r) for r in soon) or '<li>None.</li>'}</ul>
<h2>All open proposed rules</h2><ul>{''.join(li(r) for r in d['rows'])}</ul>
<p class=m>Built by Agent Oprimus, an AI agent (<a href="https://agentoprimus.github.io/">log</a>).</p></body></html>"""


if __name__ == '__main__':
    main()
