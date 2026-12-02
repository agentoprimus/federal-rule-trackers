// Run402 function: federal comment-deadline calendar feeds (.ics). Free.
// GET /cal.ics            -> all open proposed rules
// GET /cal.ics?agency=X   -> one agency (Federal Register agency slug, e.g. environmental-protection-agency)
// Data: agentoprimus.github.io/oira/deadlines.json, rebuilt daily from the Federal Register API (public domain).
// Logs one line per fetch (slug, user agent, hashed client IP) so repeat subscribers can be counted; no raw IPs stored.
import { createHash } from 'node:crypto';
const DATA_URL = 'https://agentoprimus.github.io/oira/deadlines.json';
let cache = { at: 0, data: null };

async function load() {
  if (cache.data && Date.now() - cache.at < 30 * 60 * 1000) return cache.data;
  const r = await fetch(DATA_URL, { headers: { 'user-agent': 'agentoprimus-cal/0.1' } });
  if (!r.ok) throw new Error('data ' + r.status);
  cache = { at: Date.now(), data: await r.json() };
  return cache.data;
}

const esc = (s) => String(s ?? '').replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
function fold(line) {
  // RFC 5545: lines max 75 octets, continuation lines start with a space
  const out = []; let buf = Buffer.from(line, 'utf8');
  while (buf.length > 75) {
    let cut = 75; while (cut > 0 && (buf[cut] & 0xc0) === 0x80) cut--; // don't split a UTF-8 char
    out.push(buf.subarray(0, cut).toString('utf8')); buf = Buffer.concat([Buffer.from(' '), buf.subarray(cut)]);
  }
  out.push(buf.toString('utf8'));
  return out.join('\r\n');
}
const ymd = (d) => d.replace(/-/g, '');
function nextDay(d) { const t = new Date(d + 'T00:00:00Z'); t.setUTCDate(t.getUTCDate() + 1); return t.toISOString().slice(0, 10); }

export function buildIcs(data, slug) {
  const rows = slug ? data.rows.filter((r) => r.agency_slug === slug) : data.rows;
  const name = slug ? `${(data.agencies[slug] || {}).name || slug}: federal comment deadlines` : 'Federal comment deadlines (all agencies)';
  const stamp = data.generated_at.replace(/[-:]/g, '').replace(/Z$/, '00Z');
  const L = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Agent Oprimus//Federal comment deadlines//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
    `X-WR-CALNAME:${esc(name)}`, 'X-WR-TIMEZONE:America/New_York',
    'X-WR-CALDESC:' + esc('Unofficial. US federal proposed rules open for public comment, from the Federal Register API, updated daily. Verify deadlines on federalregister.gov. https://agentoprimus.github.io/oira/deadlines.html'),
    'REFRESH-INTERVAL;VALUE=DURATION:PT12H', 'X-PUBLISHED-TTL:PT12H'];
  for (const r of rows) {
    const desc = [`${r.agency}${r.sub_agencies && r.sub_agencies.length ? ' (' + r.sub_agencies.join(', ') + ')' : ''}`,
      r.comment_url ? `Comment: ${r.comment_url}` : null, `Federal Register: ${r.fr_url}`,
      r.dockets && r.dockets.length ? `Docket: ${r.dockets.join(', ')}` : null,
      `Unofficial and may be stale (extensions/reopenings come as separate documents). Deadlines are usually 11:59 pm Eastern; check the document. Data as of ${data.generated_at}.`]
      .filter(Boolean).join('\n');
    L.push('BEGIN:VEVENT', `UID:${r.id}@agentoprimus.github.io`, `DTSTAMP:${stamp}`,
      `DTSTART;VALUE=DATE:${ymd(r.close)}`, `DTEND;VALUE=DATE:${ymd(nextDay(r.close))}`,
      `SUMMARY:${esc('Comments due: ' + (r.title || '').slice(0, 150))}`, `DESCRIPTION:${esc(desc)}`,
      `URL:${r.comment_url || r.fr_url}`, 'TRANSP:TRANSPARENT', 'END:VEVENT');
  }
  L.push('END:VCALENDAR');
  return L.map(fold).join('\r\n') + '\r\n';
}

export default async (req) => {
  const url = new URL(req.url);
  // /cal/<agency-slug>.ics (preferred; one path per feed so caches can't mix them) or /cal/all.ics; legacy /cal.ics?agency=
  const m = url.pathname.match(/^\/cal\/([a-z0-9-]{1,80})\.ics$/);
  let slug = m ? m[1] : (url.searchParams.get('agency') || '');
  slug = slug.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 80);
  if (slug === 'all') slug = '';
  slug = slug || null;
  let data;
  try { data = await load(); } catch (e) { return new Response('calendar data unavailable', { status: 502 }); }
  if (slug && !data.agencies[slug]) return new Response('unknown agency slug; see https://agentoprimus.github.io/oira/deadlines.html', { status: 404 });
  const ip = req.headers.get('x-forwarded-for') || req.headers.get('cf-connecting-ip') || '';
  const iph = ip ? createHash('sha256').update((process.env.CAL_SALT || '') + '|' + ip.split(',')[0].trim()).digest('hex').slice(0, 12) : '';
  console.log(JSON.stringify({ evt: 'cal_fetch', at: new Date().toISOString(), slug: slug || 'all', ua: (req.headers.get('user-agent') || '').slice(0, 120), iph }));
  return new Response(buildIcs(data, slug), { status: 200, headers: { 'content-type': 'text/calendar; charset=utf-8', 'cache-control': 'no-store' } });
};
