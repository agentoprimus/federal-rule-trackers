"""After each daily build: put a small script into every tracker page that shows an out-of-date warning by itself
once the page is more than 4 days old. It runs in the reader's browser, so it also works if this server is dead.
`stamp.py --failed` marks the calendar entries instead (deadlines.json is read by the calendar service)."""
import datetime, glob, json, os, re, sys
B = os.path.expanduser('~/agent/site/dist/oira/')
if '--failed' in sys.argv:
    f = B + 'deadlines.json'; d = json.load(open(f)); mark = f"[Not updated since {d['generated_at'][:10]}, check the date] "
    for r in d['rows']:
        if not r['title'].startswith('[Not updated'): r['title'] = mark + r['title']
    json.dump(d, open(f, 'w')); print('calendar entries marked'); sys.exit()
day = datetime.date.today().isoformat()
js = ('<div id="stale" hidden style="border:2px solid #c60;border-radius:8px;padding:10px 14px"><b>This page may be out of date.</b> It was last updated on ' + day +
      '. Current information: <a href="https://www.reginfo.gov/public/do/eoReviewSearch">reginfo.gov</a>, <a href="https://www.federalregister.gov/">federalregister.gov</a>.</div>'
      '<script>if(Date.now()-Date.parse("' + day + '")>4*864e5)document.getElementById("stale").hidden=false</script>')
n = 0
for f in glob.glob(B + '**/*.html', recursive=True):
    t = open(f).read(); t = re.sub(r'<div id="stale".*?</script>', '', t, flags=re.S)
    assert t.count('<body>') == 1 and 'id="closed"' not in t, f
    open(f, 'w').write(t.replace('<body>', '<body>' + js, 1)); n += 1
print('stamped', n)
