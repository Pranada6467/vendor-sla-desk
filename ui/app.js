// SLA Evidence Desk: vendor incidents, investigations and reviewed evidence packets.
// Plain React without a build step. React, client, showToast and the SDK pages are globals.
// The platform enforces every rule shown here (access policies, state rules, workflows); this file
// only explains them and hides controls that would be refused.
(function () {
  var h = React.createElement;
  var F = React.Fragment;

  // ── Constants (the enums mirror schemas.py) ───────────────────────────────────────────────
  var CRITICALITY = ['tier_1', 'tier_2', 'tier_3'];
  var EVIDENCE_KINDS = ['log_excerpt', 'metric', 'status_snapshot', 'customer_ticket'];
  var LABEL = {
    tier_1: 'Tier 1 (customer facing)', tier_2: 'Tier 2', tier_3: 'Tier 3',
    log_excerpt: 'Log excerpt', metric: 'Metric', status_snapshot: 'Status snapshot',
    customer_ticket: 'Customer ticket',
    open: 'Open', confirmed: 'Impact confirmed', dismissed: 'No impact',
    packet_submitted: 'Packet submitted',
    pending: 'Waiting for a decision', approved: 'Approved', rejected: 'Rejected',
    withdrawn: 'Withdrawn', draft: 'Draft', submitted: 'Submitted', refused: 'Refused',
    compensated: 'Rolled back', needs_attention: 'Needs an admin',
    critical: 'Critical', major: 'Major', minor: 'Minor', maintenance: 'Maintenance', none: 'No impact'
  };
  // tone and symbol: a status never relies on colour alone
  var TONE = {
    critical: ['bad', '▲'], major: ['warn', '◆'], minor: ['info', '●'], maintenance: ['mute', '■'], none: ['mute', '○'],
    open: ['info', '●'], confirmed: ['warn', '◆'], dismissed: ['mute', '○'], packet_submitted: ['good', '✓'],
    pending: ['warn', '◆'], approved: ['good', '✓'], rejected: ['bad', '✕'], withdrawn: ['mute', '○'], draft: ['mute', '○'],
    submitted: ['good', '✓'], refused: ['bad', '✕'], compensated: ['warn', '↺'], needs_attention: ['bad', '!']
  };
  var IMPACTS = ['critical', 'major', 'minor', 'maintenance', 'none'];
  var CLOSED = ['resolved', 'postmortem', 'completed'];
  var SYNC_NEWEST = 25;      // incidents kept per vendor and sync
  var PAGE_SIZE = 20;
  var SUPPORT = 'support@your-company.example';
  var APP = 'SLA Evidence Desk';

  // ── Helpers ───────────────────────────────────────────────────────────────────────────────
  function label(v) { return LABEL[v] || String(v || '').replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); }); }
  function by(list, uuid) { return (list || []).filter(function (x) { return x.uuid === uuid; })[0]; }
  function isClosed(i) { return CLOSED.indexOf(i.status) >= 0 || !!i.resolved_at; }
  function parseTime(s) {      // platform stamps are UTC but often carry no offset
    if (!s) return null;
    var t = new Date(/(Z|[+-]\d\d:?\d\d)$/.test(s) ? s : s + 'Z');
    return isNaN(t) ? null : t;
  }
  var DT = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' });
  function when(s) { var t = parseTime(s); return t ? DT.format(t) + ' UTC' : 'Not recorded'; }
  function duration(min) {
    if (min === null || min === undefined) return 'Ongoing';
    var d = Math.floor(min / 1440), hrs = Math.floor((min % 1440) / 60), m = min % 60;
    return d ? d + 'd ' + hrs + 'h' : hrs ? hrs + 'h ' + m + 'm' : m + 'm';
  }
  function usd(n) { return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(n); }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function safeHref(u) {
    var s = String(u || '').trim();
    if (!/^https?:\/\//i.test(s)) return null;
    try {
      var parsed = new URL(s);
      return (parsed.protocol === 'http:' || parsed.protocol === 'https:') && parsed.hostname ? s : null;
    } catch (_) {
      return null;
    }
  }   // feed links are untrusted
  function slugify(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48); }
  function reason(e) {
    var b = (e && e.body) || {}, m = b.message || (typeof b.detail === 'string' && b.detail) || b.error || (e && e.message) || 'Something went wrong.';
    return String(m).replace(/^HTTP \d+:\s*/, '').replace(/^(Create|Update) Failed: /, '').replace(/^Validation failed for [\w:]+: /, '');
  }
  function me() { return (client.userInfo && (client.userInfo.email || client.userInfo.username)) || ''; }
  // The UI SDK persists AI chat per (domain, tenant, project) in localStorage without user identity
  // and does not clear it on client.logout(). Wipe it on sign-out, session expiry, and user change.
  function clearAiChatStorage() {
    try { if (typeof _aiChatClearHistory === 'function') _aiChatClearHistory(client); } catch (_) {}
    try {
      var keys = [];
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf('supero_chat_') === 0) keys.push(k);
      }
      keys.forEach(function (k) { localStorage.removeItem(k); });
    } catch (_) {}
  }
  // By capability: only an admin may write contract terms. client.isAdmin() alone answers false for a
  // tenant admin whose policy lists explicit rules.
  function role() {
    if (client.isAdmin() || client.can('create', 'vendor_contract')) return 'admin';
    return client.can('create', 'investigation') ? 'owner' : 'viewer';
  }
  function pool(items, size, fn) {     // run fn over items, `size` at a time
    var next = 0;
    function worker() { return next < items.length ? Promise.resolve(fn(items[next++])).then(worker) : Promise.resolve(); }
    return Promise.all(Array.apply(null, { length: Math.min(size, items.length) }).map(worker));
  }

  // ── Statuspage v2 sync ────────────────────────────────────────────────────────────────────
  function baseUrl(u) { return String(u || '').trim().replace(/\/+$/, '').replace(/\/api\/v2\/.*$/, ''); }
  function fetchFeed(url) {
    return fetch(baseUrl(url) + '/api/v2/incidents.json', { headers: { Accept: 'application/json' } }).then(function (r) {
      if (!r.ok) throw new Error('The status page answered HTTP ' + r.status + '.');
      return r.json();
    }).then(function (d) {
      if (!d || !Array.isArray(d.incidents)) throw new Error('This address does not return a Statuspage v2 incident list.');
      return d;
    }, function (e) {
      throw new Error(e instanceof TypeError ? 'The status page could not be reached from this browser.' : e.message);
    });
  }
  // Feeds differ: some have no components, started_at or shortlink; some close with "postmortem".
  var RESOLVED_STATES = { resolved: 1, postmortem: 1, completed: 1 };
  var MAX_COMPONENTS = 40;
  function toRecord(vendor, x) {
    var externalId = x && x.id !== undefined && x.id !== null ? String(x.id).trim() : '';
    if (!externalId) return null;
    var status = String(x.status || 'investigating').trim().toLowerCase();
    var impact = String(x.impact || 'none').trim().toLowerCase();
    var updates = Array.isArray(x.incident_updates) ? x.incident_updates : [];
    var oldestUpdate = updates.length ? updates[updates.length - 1] : null;
    var start = x.started_at || x.created_at || (oldestUpdate && oldestUpdate.created_at) || null;
    var end = x.resolved_at || (RESOLVED_STATES[status] ? (x.updated_at || null) : null);
    var a = parseTime(start), b = parseTime(end);
    var title = String(x.name || '').trim() || ('Incident ' + externalId);
    var comps = (Array.isArray(x.components) ? x.components : []).map(function (c) {
      if (typeof c === 'string') return c.trim();
      return c && typeof c === 'object' && c.name ? String(c.name).trim() : '';
    }).filter(Boolean).slice(0, MAX_COMPONENTS);
    return {
      name: vendor.slug + '-' + externalId, display_name: Array.from(title).slice(0, 120).join(''), parent_type: 'tenant', vendor_uuid: vendor.uuid,
      external_id: externalId, title: title, impact: impact, status: status,
      started_at: start, resolved_at: end,
      duration_minutes: (a && b) ? Math.max(0, Math.floor(((b - a) / 60000) + 0.5)) : null,
      affected_components_json: comps,
      source_url: safeHref(x.shortlink) || baseUrl(vendor.statuspage_base_url) + '/incidents/' + encodeURIComponent(externalId)
    };
  }
  function sameTime(a, b) {
    if (!a && !b) return true;
    var pa = parseTime(a), pb = parseTime(b);
    return pa && pb ? pa.getTime() === pb.getTime() : (a || null) === (b || null);
  }
  function sameIncident(old, rec) {
    if (!old) return false;
    return old.status === rec.status && old.impact === rec.impact && old.title === rec.title &&
      (old.display_name || null) === (rec.display_name || null) &&
      sameTime(old.started_at, rec.started_at) &&
      sameTime(old.resolved_at, rec.resolved_at) &&
      (old.duration_minutes == null ? null : old.duration_minutes) === (rec.duration_minutes == null ? null : rec.duration_minutes) &&
      (old.source_url || null) === (rec.source_url || null) &&
      JSON.stringify(old.affected_components_json || []) === JSON.stringify(rec.affected_components_json || []);
  }
  function syncVendor(vendor) {
    var out = { added: 0, updated: 0, unchanged: 0, failed: 0 };
    return Promise.all([
      fetchFeed(vendor.statuspage_base_url),
      client.queryObjects('vendor_incident', { op: 'and', conditions: [{ field: 'vendor_uuid', op: 'eq', value: vendor.uuid }] }, { limit: 500 })
    ]).then(function (r) {
      var known = {};
      r[1].forEach(function (i) { known[i.name] = i; });
      var chosen = r[0].incidents.filter(function (x, idx) {
        if (idx < SYNC_NEWEST) return true;
        var id = x && x.id !== undefined && x.id !== null ? String(x.id).trim() : '';
        return Boolean(id && known[vendor.slug + '-' + id]);
      });
      return pool(chosen, 4, function (x) {
        var rec = toRecord(vendor, x);
        if (!rec) { out.failed++; out.error = 'Skipped incident missing id.'; return null; }
        var old = known[rec.name];
        if (sameIncident(old, rec)) { out.unchanged++; return null; }
        return (old ? client.updateObject('vendor_incident', old.uuid, rec) : client.createObject('vendor_incident', rec))
          .then(function () { out[old ? 'updated' : 'added']++; }, function (e) {
            if (!old && e && e.status === 409) out.unchanged++; else { out.failed++; out.error = reason(e); }
          });
      });
    }).then(function () {
      if (out.failed > 0) return null;
      return client.updateObject('vendor', vendor.uuid, { last_synced_at: new Date().toISOString() });
    }).then(function () { return out; });
  }
  function audit(entityType, uuid, action, details) {
    return client.createObject('audit_entry', {
      name: 'audit-' + action + '-' + uuid + '-' + Date.now(), display_name: label(action), parent_type: 'tenant',
      entity_type: entityType, entity_uuid: uuid, actor: me(), action: action, details: details || ''
    });
  }

  // ── Look ──────────────────────────────────────────────────────────────────────────────────
  var CSS = [
    '#root,#app,#__next,#supero-preloader{display:none!important}',
    '#myapp-root{position:fixed;inset:0;overflow:auto;z-index:1;background:#f4f6f5}',
    // The SDK's sign-in and settings pages take their colours from these variables.
    ':root{--supero-50:#eef5f4;--supero-100:#d6e8e5;--supero-200:#b0d3ce;--supero-300:#7fb8b0;--supero-400:#4a968d;--supero-500:#1f766d;--supero-600:#0b5c56;--supero-700:#084640;--supero-800:#0a3834;--supero-900:#10201e;--supero-950:#0a1514}',
    'body:has([data-supero-attribution]) #supero-attribution{display:none}',
    '.ed{--ink:#14211f;--mid:#4a5a57;--line:#d5dcda;--edge:#7b8985;--card:#fff;--ground:#f4f6f5;--teal:#0b5c56;--teal2:#084640;--wash:#e6efed;',
    'color:var(--ink);font:400 15px/1.5 "IBM Plex Sans",system-ui,sans-serif;min-height:100%}',
    '.ed *{box-sizing:border-box}.ed a{color:var(--teal);text-underline-offset:3px}.ed h1,.ed h2,.ed h3,.ed p{margin:0}',
    '.ed :focus-visible{outline:3px solid #0b5c56;outline-offset:2px;border-radius:4px}',
    '.ed .num,.ed .mono{font-family:"IBM Plex Mono",ui-monospace,monospace;font-variant-numeric:tabular-nums}',
    '.ed h1{font-size:26px;line-height:1.2;font-weight:600;letter-spacing:-.01em}.ed h2{font-size:17px;font-weight:600}.ed h3{font-size:15px;font-weight:600}',
    '.muted{color:var(--mid)}.small{font-size:13px}.stack{display:grid;gap:16px}.stack>*{min-width:0}.tight{display:grid;gap:6px}',
    '.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.between{justify-content:space-between}',
    '.shell{display:grid;grid-template-columns:232px minmax(0,1fr);min-height:100%}',
    '.side{background:#10201e;color:#e8efed;padding:20px 14px;display:flex;flex-direction:column;gap:4px;position:sticky;top:0;height:100vh;overflow:auto}',
    '.side a,.side button.link{color:#d3dfdc;text-decoration:none;padding:10px 12px;border-radius:6px;display:block;font-size:14.5px;text-align:left;width:100%}',
    '.side a:hover{background:#1b322f}.side a[aria-current=page]{background:#254540;color:#fff;font-weight:600}.side :focus-visible{outline-color:#8fd3c8}',
    '.brand{font-weight:600;font-size:16px;padding:4px 12px 16px;color:#fff}.who{margin-top:auto;padding:12px;font-size:13px;color:#b9c9c5;overflow-wrap:anywhere}',
    '.main{padding:28px 32px 20px;max-width:1240px;width:100%;display:flex;flex-direction:column;min-height:100vh}.main>main{flex:1}',
    '.topbar{display:none}',
    '.btn{appearance:none;font-family:inherit;font-size:14.5px;line-height:1.2;font-weight:600;border-radius:6px;padding:11px 16px;min-height:44px;cursor:pointer;border:1px solid var(--edge);background:#fff;color:var(--ink);text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:8px}',
    '.btn:hover{background:var(--wash)}.btn[disabled]{opacity:.55;cursor:not-allowed}.ed .btn.pri{background:var(--teal);border-color:var(--teal);color:#fff}.ed .btn.pri:hover{background:var(--teal2)}',
    '.btn.danger{color:#94241b;border-color:#b3443a}.btn.sm{min-height:36px;padding:7px 12px;font-size:13.5px}',
    'button.link{appearance:none;background:none;border:0;padding:4px 0;color:var(--teal);font:inherit;text-decoration:underline;text-underline-offset:3px;cursor:pointer}',
    '.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:18px}.card>h2{margin-bottom:12px}',
    '.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));border:1px solid var(--line);border-radius:8px;background:#fff;overflow:hidden}',
    '.kpi{padding:16px 18px;box-shadow:1px 0 0 var(--line),0 1px 0 var(--line)}.kpi b{display:block;font-size:30px;line-height:1.15;font-weight:600}.kpi span{font-size:13.5px;font-weight:600}.kpi p{font-size:13px;color:var(--mid)}',
    '.tag{display:inline-flex;gap:6px;align-items:center;border-radius:4px;padding:3px 8px;font-size:13px;font-weight:600;white-space:nowrap}',
    '.t-bad{background:#fbe7e4;color:#8a2018}.t-warn{background:#fbeccd;color:#6d4300}.t-info{background:#e0ecf8;color:#174a7c}.t-good{background:#dcefe3;color:#17552f}.t-mute{background:#e9eceb;color:#43504d}',
    '.note{border-radius:6px;padding:12px 14px;font-size:14px}.note.t-bad,.note.t-warn,.note.t-info,.note.t-good,.note.t-mute{white-space:normal}',
    '.field{display:grid;gap:5px}.field>label,.field>.lab{font-weight:600;font-size:14px}.field .hint{font-size:13px;color:var(--mid)}',
    '.inp{width:100%;font-family:inherit;font-size:16px;line-height:1.4;color:var(--ink);background:#fff;border:1px solid var(--edge);border-radius:6px;padding:9px 11px;min-height:44px}textarea.inp{min-height:92px;resize:vertical}',
    '.check{display:flex;gap:10px;align-items:flex-start}.check input{width:20px;height:20px;margin:2px 0 0;accent-color:#0b5c56;flex:none}',
    '.filters{display:grid;grid-template-columns:2fr repeat(4,1fr);gap:10px}.filters .inp{font-size:16px}',
    '.tbl{overflow-x:auto;border:1px solid var(--line);border-radius:8px;background:#fff}.tbl table{border-collapse:collapse;width:100%;font-size:14.5px}',
    '.tbl th{text-align:left;font-size:13px;font-weight:600;color:var(--mid);background:#eef2f1;padding:10px 14px;white-space:nowrap}.tbl td{padding:12px 14px;border-top:1px solid var(--line);vertical-align:top}.tbl .r{text-align:right}',
    '.tbl td a{font-weight:600}.tbl tr:hover td{background:#fafcfb}.nowrap{white-space:nowrap}',
    '.two{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:18px;align-items:start}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px}',
    '.facts{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:8px 18px;margin:0}.facts dt{color:var(--mid);font-size:14px}.facts dd{margin:0;overflow-wrap:anywhere}',
    '.prose{white-space:pre-wrap;overflow-wrap:anywhere}.list{list-style:none;margin:0;padding:0}.list>li{padding:12px 0;border-top:1px solid var(--line)}.list>li:first-child{border-top:0;padding-top:0}',
    '.empty{border:1px dashed var(--edge);border-radius:8px;padding:28px 20px;text-align:center;background:#fff}.empty h3{margin-bottom:4px}.empty .btn{margin-top:14px}',
    '.foot{border-top:1px solid var(--line);margin-top:36px;padding:16px 0 4px;font-size:13.5px;display:flex;gap:6px 18px;flex-wrap:wrap;color:var(--mid)}',
    '.pub{max-width:1080px;margin:0 auto;padding:20px 24px}.hero{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:44px;align-items:center;padding:52px 0 60px}',
    '.ed .hero h1{font-size:clamp(32px,4.6vw,50px);line-height:1.08;letter-spacing:-.025em}.hero p{font-size:18px;margin:18px 0 26px;color:var(--mid);max-width:34em}',
    '.band{padding:40px 0;border-top:1px solid var(--line)}.band>h2{font-size:23px;margin-bottom:18px}.three{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:26px}.three p{color:var(--mid);margin-top:6px}',
    '.doc{max-width:760px}.doc h2{margin:28px 0 8px}.doc p,.doc li{margin-bottom:8px}.doc ol,.doc ul{padding-left:22px;margin:0}',
    '.skip{position:absolute;left:-999px}.skip:focus{left:12px;top:12px;background:#fff;padding:10px 14px;z-index:60}',
    '@media(max-width:900px){.shell{display:block}.side{display:none}.side.open{display:flex;position:static;height:auto}.side .brand{display:none}.main{padding:18px 16px}.two,.hero,.three{grid-template-columns:minmax(0,1fr)}.hero{padding:28px 0 36px;gap:28px}',
    '.topbar{display:flex;justify-content:space-between;align-items:center;background:#10201e;color:#fff;padding:10px 16px;font-weight:600;position:sticky;top:0;z-index:20}.topbar .btn{background:transparent;color:#fff;border-color:#8fa5a0}',
    '.filters{grid-template-columns:1fr 1fr}.filters>:first-child{grid-column:1/-1}}',
    '@media(max-width:640px){.tbl.fold thead{position:absolute;left:-9999px}.tbl.fold table,.tbl.fold tbody,.tbl.fold tr,.tbl.fold td{display:block;width:100%}.tbl.fold tr{border-top:1px solid var(--line);padding:10px 0}.tbl.fold td{border:0;padding:3px 14px;text-align:left}',
    '.tbl.fold td[data-l]:before{content:attr(data-l) ": ";color:var(--mid);font-size:13px}}',
    '@media(prefers-reduced-motion:reduce){.ed *{transition:none!important;animation:none!important}}'
  ].join('\n');

  // ── Small components ──────────────────────────────────────────────────────────────────────
  var idSeq = 0;
  function useId() { return React.useState(function () { return 'ed-' + (++idSeq); })[0]; }
  function Tag(p) { var t = TONE[p.v] || ['mute', '○']; return h('span', { className: 'tag t-' + t[0] }, h('span', { 'aria-hidden': true }, t[1]), p.text || label(p.v)); }
  function Note(p) { return h('div', { className: 'note t-' + (p.tone || 'info'), role: p.tone === 'bad' ? 'alert' : 'status' }, p.children); }
  function Btn(p) {
    var props = Object.assign({ type: 'button' }, p, { className: 'btn ' + (p.kind || '') + (p.sm ? ' sm' : ''), disabled: p.disabled || p.busy });
    delete props.kind; delete props.busy; delete props.sm;
    return h('button', props, p.busy ? 'Working…' : p.children);
  }
  function Field(p) {   // p.as: input (default) | textarea | select
    var id = useId(), hint = p.hint || p.error, props = Object.assign({
      id: id, className: 'inp', value: p.value === undefined || p.value === null ? '' : p.value,
      onChange: function (e) { p.onChange(e.target.value); }, required: p.required, disabled: p.disabled, 'aria-describedby': hint ? id + '-h' : undefined, 'aria-invalid': p.error ? true : undefined
    }, p.input);
    return h('div', { className: 'field' }, h('label', { htmlFor: id }, p.label, p.required ? null : p.optional ? h('span', { className: 'muted', style: { fontWeight: 400 } }, ' (optional)') : null),
      h(p.as || 'input', props, p.options ? p.options.map(function (o) { var v = o.value === undefined ? o : o.value; return h('option', { key: v, value: v }, o.label || label(v)); }) : undefined),
      hint ? h('span', { id: id + '-h', className: 'hint', role: p.error ? 'alert' : undefined, style: p.error ? { color: '#8a2018' } : null }, hint) : null);
  }
  function Check(p) {
    var id = useId();
    return h('div', { className: 'check' }, h('input', { id: id, type: 'checkbox', checked: !!p.checked, disabled: p.disabled, 'aria-describedby': id + '-h', onChange: function (e) { p.onChange(e.target.checked); } }),
      h('div', null, h('label', { htmlFor: id, style: { fontWeight: 600 } }, p.label), h('div', { id: id + '-h', className: 'small muted' }, p.hint)));
  }
  function Empty(p) { return h('div', { className: 'empty' }, h('h3', null, p.title), h('p', { className: 'muted' }, p.text), p.children); }
  function Head(p) {
    React.useEffect(function () { document.title = p.title + ' · ' + APP; }, [p.title]);
    return h('header', { className: 'row between', style: { marginBottom: 20 } }, h('div', { className: 'tight' },
      p.back ? h('a', { href: p.back[0], className: 'small' }, '← ' + p.back[1]) : null, h('h1', null, p.title), p.sub ? h('div', { className: 'muted', style: { maxWidth: '70ch' } }, p.sub) : null),
      p.children ? h('div', { className: 'row' }, p.children) : null);
  }
  function Table(p) {   // columns: {t: title, r: right aligned, c: fn(row)}
    return h('div', { className: 'tbl fold', tabIndex: 0, role: 'region', 'aria-label': p.label }, h('table', null,
      h('thead', null, h('tr', null, p.cols.map(function (c) { return h('th', { key: c.t, scope: 'col', className: c.r ? 'r' : '' }, c.t); }))),
      h('tbody', null, p.rows.map(function (x) {
        return h('tr', { key: x.uuid }, p.cols.map(function (c, i) { return h('td', { key: c.t, 'data-l': i ? c.t : undefined, className: c.r ? 'r num nowrap' : '' }, c.c(x)); }));
      }))));
  }
  function Facts(p) { return h('dl', { className: 'facts' }, p.items.filter(Boolean).map(function (x) { return h(F, { key: x[0] }, h('dt', null, x[0]), h('dd', null, x[1])); })); }
  // Runs an async action once at a time and shows its error next to the button that caused it.
  function useAction() {
    var b = React.useState(null), e = React.useState('');
    return { busy: b[0], error: e[0], clear: function () { e[1](''); }, run: function (key, fn) {
      if (b[0]) return Promise.resolve();
      b[1](key); e[1]('');
      return Promise.resolve().then(fn).catch(function (x) { e[1](reason(x)); }).then(function () { b[1](null); });
    } };
  }

  // ── Data: one cache for the signed-in session ─────────────────────────────────────────────
  var READS = {
    viewer: ['vendor', 'vendor_incident', 'internal_service', 'investigation', 'claim_packet'],
    owner: ['vendor', 'vendor_incident', 'internal_service', 'investigation', 'evidence_item', 'packet_submission', 'claim_packet'],
    admin: ['vendor', 'vendor_incident', 'internal_service', 'investigation', 'evidence_item', 'packet_submission', 'claim_packet', 'vendor_contract', 'audit_entry']
  };
  function useDesk() {
    var s = React.useState({ ready: false, error: '', data: {} }), st = s[0], set = s[1], alive = React.useRef(true);
    var load = React.useCallback(function (types) {
      return Promise.all(types.map(function (t) {
        return client.getObjects(t, { limit: 500, sort_by: 'created_at', sort_order: 'desc' }).then(function (r) { return [t, Array.isArray(r) ? r : r.results || []]; });
      })).then(function (pairs) {
        if (alive.current) set(function (old) { var d = Object.assign({}, old.data); pairs.forEach(function (p) { d[p[0]] = p[1]; }); return { ready: true, error: '', data: d }; });
      });
    }, []);
    var reload = React.useCallback(function () {
      return load(READS[role()]).catch(function (e) { if (alive.current) set(function (o) { return Object.assign({}, o, { error: reason(e) }); }); });
    }, []);
    React.useEffect(function () { alive.current = true; reload(); return function () { alive.current = false; }; }, []);
    var d = st.data;
    return { ready: st.ready, error: st.error, reload: reload, load: load, role: role(), get: function (t) { return d[t] || []; },
      vendor: function (u) { return by(d.vendor, u) || {}; }, incident: function (u) { return by(d.vendor_incident, u) || {}; }, service: function (u) { return by(d.internal_service, u) || {}; } };
  }

  // ── Incident board ────────────────────────────────────────────────────────────────────────
  function Kpis(p) {
    var d = p.desk, inv = d.get('investigation'), hit = inv.filter(function (i) { return i.investigation_state === 'confirmed' || i.investigation_state === 'packet_submitted'; });
    var terms = d.get('vendor').some(function (v) { return v.contract_on_file; });
    var eligible = hit.filter(function (i) { var x = d.incident(i.incident_uuid); return i.investigation_state === 'confirmed' && x.resolved_at && d.vendor(x.vendor_uuid).contract_on_file; });
    var mine = d.role === 'owner' ? 'On your services' : 'Across all services';
    var tiles = [
      ['Active incidents', d.get('vendor_incident').filter(function (i) { return !isClosed(i); }).length, 'Not resolved by the vendor yet'],
      ['Confirmed impacts', hit.length, mine],
      ['Open evidence packets', d.get('claim_packet').filter(function (x) { return x.status === 'pending'; }).length, 'Waiting for an admin decision']
    ];
    if (d.role === 'viewer') tiles[2] = ['Published packets', d.get('claim_packet').length, 'Approved and shared with viewers'];
    // Shown only when an admin has entered contract terms. It counts cases and never shows money.
    if (terms) tiles.push(['Can request an SLA credit', eligible.length, 'Confirmed, resolved and covered by contract terms']);
    return h('section', { className: 'kpis', 'aria-label': 'Key numbers' }, tiles.map(function (t) { return h('div', { className: 'kpi', key: t[0] }, h('span', null, t[0]), h('b', null, t[1]), h('p', null, t[2])); }));
  }
  function Board(p) {
    var d = p.desk, f = React.useState({ q: '', vendor: '', impact: '', state: '', sort: 'new' }), v = f[0], pg = React.useState(0), page = pg[0];
    function set(k) { return function (x) { var n = Object.assign({}, v); n[k] = x; f[1](n); pg[1](0); }; }
    var states = {};
    d.get('investigation').forEach(function (i) { (states[i.incident_uuid] = states[i.incident_uuid] || []).push(i); });
    var all = d.get('vendor_incident'), q = v.q.trim().toLowerCase();
    var rows = all.filter(function (i) {
      return (!v.vendor || i.vendor_uuid === v.vendor) && (!v.impact || i.impact === v.impact) &&
        (!v.state || (v.state === 'active' ? !isClosed(i) : v.state === 'todo' ? !states[i.uuid] : (states[i.uuid] || []).some(function (x) { return x.investigation_state === v.state; }))) &&
        (!q || (i.title + ' ' + (i.affected_components_json || []).join(' ') + ' ' + (d.vendor(i.vendor_uuid).display_name || '')).toLowerCase().indexOf(q) >= 0);
    }).sort(function (a, b) {
      if (v.sort === 'long') return (b.duration_minutes || 0) - (a.duration_minutes || 0);
      if (v.sort === 'impact') return IMPACTS.indexOf(a.impact) - IMPACTS.indexOf(b.impact) || (a.started_at < b.started_at ? 1 : -1);
      return (a.started_at || '') < (b.started_at || '') ? 1 : -1;
    });
    var shown = rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE), pages = Math.ceil(rows.length / PAGE_SIZE);
    return h('div', { className: 'stack' }, h(Head, { title: 'Incident board', sub: 'Incidents read from the vendors\u2019 public status pages.' },
      d.role === 'admin' ? h('a', { className: 'btn pri', href: '#/vendors' }, 'Sync vendor feeds') : d.role === 'owner' ? h('a', { className: 'btn pri', href: '#/services' }, 'My investigations') : null),
      h(Kpis, { desk: d }),
      !all.length ? h(Empty, { title: 'No incidents synced yet', text: d.role === 'admin' ? 'Run the first sync to read the vendors\u2019 public incident feeds.' : 'An admin has to run the first sync of the vendor feeds.' }, d.role === 'admin' ? h('a', { className: 'btn', href: '#/vendors' }, 'Go to vendors') : null) : h(F, null,
        h('div', { className: 'filters' },
          h(Field, { label: 'Search', value: v.q, onChange: set('q'), input: { type: 'search', placeholder: 'Title, component or vendor' } }),
          h(Field, { label: 'Vendor', as: 'select', value: v.vendor, onChange: set('vendor'), options: [{ value: '', label: 'All vendors' }].concat(d.get('vendor').map(function (x) { return { value: x.uuid, label: x.display_name }; })) }),
          h(Field, { label: 'Vendor impact', as: 'select', value: v.impact, onChange: set('impact'), options: [{ value: '', label: 'Any impact' }].concat(IMPACTS) }),
          h(Field, { label: 'Status', as: 'select', value: v.state, onChange: set('state'), options: [{ value: '', label: 'Any status' }, { value: 'active', label: 'Active at the vendor' }, { value: 'todo', label: 'Not investigated' }, 'open', 'confirmed', 'dismissed', 'packet_submitted'] }),
          h(Field, { label: 'Sort by', as: 'select', value: v.sort, onChange: set('sort'), options: [{ value: 'new', label: 'Newest' }, { value: 'long', label: 'Longest' }, { value: 'impact', label: 'Highest impact' }] })),
        !rows.length ? h(Empty, { title: 'No incidents match', text: 'Change the search or a filter to see more.' }) : h(Table, { label: 'Vendor incidents', rows: shown, cols: [
          { t: 'Incident', c: function (i) { var c = i.affected_components_json || []; return h('div', { className: 'tight' }, h('a', { href: '#/incident/' + i.uuid }, i.title), h('span', { className: 'small muted' }, c.length ? c.slice(0, 3).join(', ') + (c.length > 3 ? ' and ' + (c.length - 3) + ' more' : '') : 'No components listed by the vendor')); } },
          { t: 'Vendor', c: function (i) { return d.vendor(i.vendor_uuid).display_name || 'Unknown'; } },
          { t: 'Impact', c: function (i) { return h(Tag, { v: i.impact }); } },
          { t: 'Started', c: function (i) { return h('span', { className: 'small nowrap' }, when(i.started_at)); } },
          { t: 'Duration', r: true, c: function (i) { return duration(i.duration_minutes); } },
          { t: 'Investigation', c: function (i) { var x = states[i.uuid]; return x ? h('div', { className: 'row' }, x.slice(0, 3).map(function (y) { return h(Tag, { key: y.uuid, v: y.investigation_state }); })) : h('span', { className: 'small muted' }, 'Not started'); } }
        ] }),
        h('div', { className: 'row between' }, h('span', { className: 'small muted', role: 'status' }, plural(rows.length, 'incident') + (pages > 1 ? ', page ' + (page + 1) + ' of ' + pages : '')),
          pages > 1 ? h('div', { className: 'row' }, h(Btn, { sm: true, disabled: !page, onClick: function () { pg[1](page - 1); } }, 'Previous'), h(Btn, { sm: true, disabled: page + 1 >= pages, onClick: function () { pg[1](page + 1); } }, 'Next')) : null)));
  }

  function IncidentPage(p) {
    var d = p.desk, i = by(d.get('vendor_incident'), p.id), svc = React.useState(''), notes = React.useState(''), act = useAction();
    if (!i) return h(Missing, { what: 'incident', back: '#/' });
    var v = d.vendor(i.vendor_uuid), mine = d.get('investigation').filter(function (x) { return x.incident_uuid === i.uuid; }), comps = i.affected_components_json || [];
    var free = d.get('internal_service').filter(function (s) { return !mine.some(function (x) { return x.service_uuid === s.uuid; }); });
    function start(e) {
      e.preventDefault();
      var s = d.service(svc[0]);
      act.run('start', function () {
        return client.createObject('investigation', { name: i.name + '-' + s.slug, display_name: s.display_name + ': ' + i.title, parent_type: 'tenant', incident_uuid: i.uuid, service_uuid: s.uuid, owner_username: s.owner_username || me(), internal_blast_radius_notes: notes[0] || undefined })
          .catch(function (x) { throw x.status === 409 && !(x.body && x.body.error_code) ? new Error('This service already has an investigation for this incident.') : x; })
          .then(function (r) { return d.load(['investigation']).then(function () { var u = r && (r.uuid || (r.data && r.data.uuid)); window.location.hash = u ? '#/investigation/' + u : '#/services'; }); });
      });
    }
    return h('div', { className: 'stack' }, h(Head, { title: i.title, back: ['#/', 'Incident board'], sub: h('span', { className: 'row' }, v.display_name, h(Tag, { v: i.impact }), h('span', null, label(i.status))) },
      safeHref(i.source_url) ? h('a', { className: 'btn', href: i.source_url, target: '_blank', rel: 'noopener noreferrer' }, 'Open on the status page ↗') : null),
      h('div', { className: 'two' },
        h('div', { className: 'stack' },
          h('section', { className: 'card' }, h('h2', null, 'What the vendor reported'), h(Facts, { items: [['Started', when(i.started_at)], ['Resolved', i.resolved_at ? when(i.resolved_at) : 'Still open'], ['Duration', duration(i.duration_minutes)], ['Components', comps.length ? comps.join(', ') : 'None listed by the vendor'], ['Vendor id', h('span', { className: 'mono small' }, i.external_id)]] })),
          h('section', { className: 'card' }, h('h2', null, 'Investigations'), mine.length ? h('ul', { className: 'list' }, mine.map(function (x) { return h('li', { key: x.uuid, className: 'row between' }, h('a', { href: '#/investigation/' + x.uuid }, d.service(x.service_uuid).display_name || 'Service'), h(Tag, { v: x.investigation_state })); })) : h('p', { className: 'muted' }, d.role === 'owner' ? 'You have not investigated this incident yet.' : 'Nobody has investigated this incident yet.'))),
        d.role === 'viewer' ? null : h('section', { className: 'card' }, h('h2', null, 'Investigate a service'),
          !d.get('internal_service').length ? h('div', { className: 'tight' }, h('p', { className: 'muted' }, 'Add a service first, then come back to this incident.'), h('a', { className: 'btn', href: '#/services' }, 'Add a service')) :
          !free.length ? h('p', { className: 'muted' }, 'Every service you can see already has an investigation for this incident.') :
          h('form', { className: 'stack', onSubmit: start },
            h(Field, { label: 'Service', as: 'select', required: true, value: svc[0], onChange: svc[1], options: [{ value: '', label: 'Choose a service' }].concat(free.map(function (s) { return { value: s.uuid, label: s.display_name }; })) }),
            h(Field, { label: 'Blast radius notes', optional: true, as: 'textarea', value: notes[0], onChange: notes[1], hint: 'Internal. Viewers never receive this field.' }),
            act.error ? h(Note, { tone: 'bad' }, act.error) : null, h(Btn, { kind: 'pri', type: 'submit', busy: act.busy === 'start', disabled: !svc[0] }, 'Start investigation')))));
  }

  // ── Vendors and sync ──────────────────────────────────────────────────────────────────────
  function Vendors(p) {
    var d = p.desk, admin = d.role === 'admin', r = React.useState({}), res = r[0], act = useAction(), form = useAction(), u = React.useState(''), list = d.get('vendor').filter(function (v) { return v.active !== false; });
    function put(id, x) { r[1](function (o) { var n = Object.assign({}, o); n[id] = x; return n; }); }
    function sync(vendors, key) {
      act.run(key, function () {
        return pool(vendors, 3, function (v) {
          put(v.uuid, { text: 'Reading the feed…', tone: 'info' });
          return syncVendor(v).then(function (o) {
            put(v.uuid, { tone: o.failed ? 'bad' : 'good', text: o.added + ' added, ' + o.updated + ' updated, ' + o.unchanged + ' unchanged' + (o.failed ? ', ' + o.failed + ' failed (' + o.error + ')' : '') });
          }, function (e) { put(v.uuid, { text: reason(e), tone: 'bad' }); });
        }).then(function () { return d.load(['vendor', 'vendor_incident']); });
      });
    }
    function add(e) {
      e.preventDefault();
      form.run('add', function () {
        var url = baseUrl(u[0]);
        if (!/^https:\/\/[^\s/]+\.[^\s/]+$/i.test(url)) throw new Error('Enter the https address of a status page, for example https://status.example.com.');
        if (d.get('vendor').some(function (v) { return baseUrl(v.statuspage_base_url).toLowerCase() === url.toLowerCase(); })) throw new Error('This status page is already on the list.');
        return fetchFeed(url).then(function (feed) {
          var name = (feed.page && feed.page.name) || url.replace(/^https:\/\//, '');
          return client.createObject('vendor', { name: slugify(name), slug: slugify(name), display_name: name, parent_type: 'tenant', statuspage_base_url: url, active: true });
        }).then(function () { u[1](''); showToast('Vendor added. Sync it to read its incidents.', 'success'); return d.load(['vendor']); });
      });
    }
    var names = list.map(function (v) { return v.slug; }), core = ['github', 'cloudflare', 'openai', 'claude', 'vercel', 'snowflake'].every(function (s) { return names.indexOf(s) >= 0; });
    return h('div', { className: 'stack' }, h(Head, { title: 'Vendors and live sync', sub: admin ? 'Your browser reads each public feed directly and stores the newest ' + SYNC_NEWEST + ' incidents. Syncing again only writes what changed.' : 'The status pages this desk follows. An admin runs the sync.' },
      admin && list.length ? h(Btn, { kind: 'pri', busy: act.busy === 'all', disabled: !!act.busy, onClick: function () { sync(list, 'all'); } }, core && list.length === 6 ? 'Sync All 6 Live Feeds' : 'Sync all ' + list.length + ' live feeds') : null),
      act.error ? h(Note, { tone: 'bad' }, act.error) : null,
      h('div', { className: 'grid' }, list.map(function (v) {
        var n = d.get('vendor_incident').filter(function (i) { return i.vendor_uuid === v.uuid; }), s = res[v.uuid];
        return h('section', { className: 'card stack', key: v.uuid, 'aria-label': v.display_name }, h('div', { className: 'tight' }, h('h2', null, v.display_name),
          h('a', { className: 'small', href: safeHref(v.statuspage_base_url) || '#/vendors', target: '_blank', rel: 'noopener noreferrer' }, v.statuspage_base_url.replace(/^https?:\/\//, '') + ' ↗'),
          h('span', { className: 'small muted' }, plural(n.length, 'incident') + ' stored. ' + (v.last_synced_at ? 'Last sync ' + when(v.last_synced_at) : 'Never synced')),
          d.role === 'viewer' ? null : h('span', { className: 'small' }, v.contract_on_file ? 'Contract terms on file' : 'No contract terms on file')),
          s ? h(Note, { tone: s.tone }, s.text) : null,
          admin ? h('div', { className: 'row' }, h(Btn, { sm: true, busy: act.busy === v.uuid, disabled: !!act.busy, onClick: function () { sync([v], v.uuid); }, 'aria-label': 'Sync ' + v.display_name }, 'Sync'), h('a', { className: 'btn sm', href: '#/vendor/' + v.uuid, 'aria-label': 'Contract terms for ' + v.display_name }, 'Contract terms')) : null);
      })),
      !list.length ? h(Empty, { title: 'No vendors yet', text: 'Vendors appear here once an admin adds a status page.' }) : null,
      admin ? h('section', { className: 'card' }, h('h2', null, 'Add any Statuspage v2 address'), h('form', { className: 'stack', onSubmit: add },
        h(Field, { label: 'Status page address', required: true, value: u[0], onChange: u[1], error: form.error, hint: 'The desk checks that /api/v2/incidents.json answers before it saves the vendor.', input: { type: 'url', placeholder: 'https://status.example.com' } }),
        h('div', null, h(Btn, { type: 'submit', busy: form.busy === 'add' }, 'Check and add vendor')))) : null);
  }

  function ContractPage(p) {
    var d = p.desk, v = by(d.get('vendor'), p.id), c = v && by(d.get('vendor_contract'), v.contract_uuid), act = useAction();
    var tiers = (c && Array.isArray(c.sla_credit_tiers_json) && c.sla_credit_tiers_json) || [];
    var s = React.useState(function () {
      return { acv: c ? c.annual_contract_value_usd : '', disc: c && c.negotiated_discount_pct != null ? c.negotiated_discount_pct : '', sla: c ? c.sla_target_pct : '', win: c ? c.claim_window_days : '', notes: (c && c.renewal_leverage_notes) || '',
        tiers: [0, 1, 2, 3].map(function (i) { return tiers[i] ? { b: tiers[i].below_uptime_pct, c: tiers[i].credit_pct } : { b: '', c: '' }; }) };
    }), f = s[0];
    if (!v) return h(Missing, { what: 'vendor', back: '#/vendors' });
    function set(k) { return function (x) { s[1](function (o) { var n = Object.assign({}, o); n[k] = x; return n; }); }; }
    function setTier(i, k) { return function (x) { set('tiers')(f.tiers.map(function (t, j) { if (i !== j) return t; var n = Object.assign({}, t); n[k] = x; return n; })); }; }
    function save(e) {
      e.preventDefault();
      act.run('save', function () {
        var ts = f.tiers.filter(function (t) { return t.b !== '' || t.c !== ''; }).map(function (t) { return { below_uptime_pct: Number(t.b), credit_pct: Number(t.c) }; });
        if (!ts.length) throw new Error('Enter at least one credit tier.');
        if (ts.some(function (t) { return !(t.below_uptime_pct > 0 && t.below_uptime_pct <= 100 && t.credit_pct > 0 && t.credit_pct <= 100); })) throw new Error('Each credit tier needs an uptime and a credit between 0 and 100 percent.');
        ts.sort(function (a, b) { return a.below_uptime_pct - b.below_uptime_pct; });
        var rec = { vendor_uuid: v.uuid, annual_contract_value_usd: Number(f.acv), sla_target_pct: Number(f.sla), claim_window_days: parseInt(f.win, 10), sla_credit_tiers_json: ts, renewal_leverage_notes: f.notes, negotiated_discount_pct: (f.disc === '' || f.disc == null) ? null : Number(f.disc) };
        var contractName = 'contract-' + v.slug;
        var upsert = c
          ? client.updateObject('vendor_contract', c.uuid, rec).then(function () { return c.uuid; })
          : client.createObject('vendor_contract', Object.assign({ name: contractName, display_name: v.display_name + ' contract', parent_type: 'tenant' }, rec))
              .then(function (r) { return r.uuid || (r.data && r.data.uuid); }, function (err) {
                if (!err || err.status !== 409) throw err;
                return client.queryObjects('vendor_contract', { op: 'and', conditions: [{ field: 'name', op: 'eq', value: contractName }] }, { limit: 1 })
                  .then(function (rows) {
                    var existing = Array.isArray(rows) ? rows[0] : (rows && rows.results && rows.results[0]);
                    if (!existing || !existing.uuid) throw err;
                    return client.updateObject('vendor_contract', existing.uuid, rec).then(function () { return existing.uuid; });
                  });
              });
        return upsert.then(function (id) {
            if (!id) throw new Error('The contract was saved, but its id did not come back. Reload the page.');
            return client.updateObject('vendor', v.uuid, { contract_uuid: id, contract_on_file: true }).then(function () { return audit('vendor_contract', id, c ? 'contract_updated' : 'contract_added', v.display_name); });
          }).then(function () { showToast('Contract terms saved.', 'success'); return d.load(['vendor', 'vendor_contract', 'audit_entry']); });
      });
    }
    function pct(o) { return Object.assign({ type: 'number', step: 'any', min: 0, max: 100, inputMode: 'decimal' }, o); }
    return h('div', { className: 'stack' }, h(Head, { title: 'Contract terms: ' + v.display_name, back: ['#/vendors', 'Vendors'], sub: 'Only admins can read these terms. Service owners only see whether terms are on file.' }),
      h('form', { className: 'card stack', onSubmit: save, style: { maxWidth: 760 } },
        c ? null : h(Note, null, 'No terms are stored for this vendor, so the desk refuses every SLA credit request and shows no dollar amount.'),
        h('div', { className: 'three', style: { gap: 14 } },
          h(Field, { label: 'Annual contract value (USD)', required: true, value: f.acv, onChange: set('acv'), input: { type: 'number', min: 0, step: 'any' } }),
          h(Field, { label: 'SLA target (% uptime)', required: true, value: f.sla, onChange: set('sla'), input: pct() }),
          h(Field, { label: 'Claim window (days)', required: true, value: f.win, onChange: set('win'), input: { type: 'number', min: 1, step: 1 } })),
        h('fieldset', { style: { border: 0, padding: 0, margin: 0 }, className: 'stack' }, h('legend', { style: { fontWeight: 600, marginBottom: 6 } }, 'Credit tiers'),
          h('p', { className: 'small muted' }, 'The highest qualifying credit tier that uptime fell below applies. The credit is a share of one month\u2019s fee.'),
          f.tiers.map(function (t, i) { return h('div', { key: i, style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 } }, h(Field, { label: 'Tier ' + (i + 1) + ': uptime below (%)', value: t.b, onChange: setTier(i, 'b'), input: pct() }), h(Field, { label: 'Tier ' + (i + 1) + ': credit (%)', value: t.c, onChange: setTier(i, 'c'), input: pct() })); })),
        h(Field, { label: 'Negotiated discount (%)', optional: true, value: f.disc, onChange: set('disc'), input: pct() }),
        h(Field, { label: 'Renewal notes', optional: true, as: 'textarea', value: f.notes, onChange: set('notes') }),
        act.error ? h(Note, { tone: 'bad' }, act.error) : null, h('div', null, h(Btn, { kind: 'pri', type: 'submit', busy: act.busy === 'save' }, 'Save contract terms'))));
  }

  // ── Services and investigations ───────────────────────────────────────────────────────────
  function Services(p) {
    var d = p.desk, act = useAction(), s = React.useState({ name: '', crit: 'tier_2', vendor: '' }), f = s[0], can = d.role !== 'viewer', list = d.get('internal_service'), inv = d.get('investigation');
    function set(k) { return function (x) { var n = Object.assign({}, f); n[k] = x; s[1](n); }; }
    function add(e) {
      e.preventDefault();
      act.run('add', function () {
        var slug = slugify(f.name);
        if (!slug) throw new Error('Enter a service name with letters or numbers.');
        return client.createObject('internal_service', { name: slug, slug: slug, display_name: f.name.trim(), parent_type: 'tenant', criticality: f.crit, primary_vendor_uuid: f.vendor || undefined, owner_username: me() })
          .catch(function (x) { throw x.status === 409 ? new Error('A service with this name already exists, possibly under another owner.') : x; })
          .then(function () { s[1]({ name: '', crit: 'tier_2', vendor: '' }); showToast('Service added.', 'success'); return d.load(['internal_service']); });
      });
    }
    function remove(x) {
      if (inv.some(function (i) { return i.service_uuid === x.uuid; })) { showToast('This service has investigations, so it cannot be removed.', 'error'); return; }
      act.run(x.uuid, function () { return client.deleteObject('internal_service', x.uuid).then(function () { showToast('Service removed.', 'success'); return d.load(['internal_service']); }); });
    }
    return h('div', { className: 'stack' }, h(Head, { title: d.role === 'owner' ? 'My services and investigations' : 'Services and investigations', sub: d.role === 'owner' ? 'You see only the services and investigations you own.' : 'Everything service owners have recorded.' }, can ? h('a', { className: 'btn pri', href: '#/' }, 'Pick an incident to investigate') : null),
      h('section', { className: 'stack' }, h('h2', null, 'Investigations'), inv.length ? h(Table, { label: 'Investigations', rows: inv, cols: [
        { t: 'Incident', c: function (i) { return h('a', { href: '#/investigation/' + i.uuid }, d.incident(i.incident_uuid).title || i.display_name); } },
        { t: 'Service', c: function (i) { return d.service(i.service_uuid).display_name || 'Removed service'; } },
        { t: 'Status', c: function (i) { return h(Tag, { v: i.investigation_state }); } },
        can ? { t: 'Evidence', r: true, c: function (i) { return d.get('evidence_item').filter(function (x) { return x.investigation_uuid === i.uuid; }).length; } } : null,
        { t: 'Owner', c: function (i) { return h('span', { className: 'small' }, i.owner_username); } }].filter(Boolean) })
        : h(Empty, { title: 'No investigations yet', text: can ? 'Open an incident on the board and choose the service it may have hurt.' : 'Service owners have not recorded any yet.' })),
      h('div', { className: can ? 'two' : '' },
        h('section', { className: 'card' }, h('h2', null, 'Services'), act.error ? h(Note, { tone: 'bad' }, act.error) : null, list.length ? h('ul', { className: 'list' }, list.map(function (x) {
          return h('li', { key: x.uuid, className: 'row between' }, h('div', null, h('h3', null, x.display_name), h('span', { className: 'small muted' }, label(x.criticality) + (x.primary_vendor_uuid ? ', depends on ' + (d.vendor(x.primary_vendor_uuid).display_name || 'a removed vendor') : '') + (d.role === 'owner' ? '' : ', owned by ' + x.owner_username))),
            can ? h(Btn, { sm: true, kind: 'danger', busy: act.busy === x.uuid, onClick: function () { remove(x); }, 'aria-label': 'Remove ' + x.display_name }, 'Remove') : null);
        })) : h('p', { className: 'muted' }, can ? 'Add the first service you run.' : 'No services recorded yet.')),
        can ? h('section', { className: 'card' }, h('h2', null, 'Add a service'), h('form', { className: 'stack', onSubmit: add },
          h(Field, { label: 'Service name', required: true, value: f.name, onChange: set('name'), input: { maxLength: 80, placeholder: 'Checkout API' } }),
          h(Field, { label: 'Criticality', as: 'select', value: f.crit, onChange: set('crit'), options: CRITICALITY }),
          h(Field, { label: 'Main vendor', optional: true, as: 'select', value: f.vendor, onChange: set('vendor'), options: [{ value: '', label: 'None' }].concat(d.get('vendor').map(function (v) { return { value: v.uuid, label: v.display_name }; })) }),
          h('div', null, h(Btn, { type: 'submit', busy: act.busy === 'add' }, 'Add service')))) : null));
  }

  function InvestigationPage(p) {
    var d = p.desk, i = by(d.get('investigation'), p.id), act = useAction(), ev = useAction();
    var s = React.useState(function () { return { sum: (i && i.customer_impact_summary) || '', blast: (i && i.internal_blast_radius_notes) || '', esc: (i && i.escalation_notes) || '' }; }), f = s[0];
    var e0 = { kind: 'log_excerpt', summary: '', url: '' }, es = React.useState(e0), e = es[0];
    if (!i) return h(Missing, { what: 'investigation', back: '#/services' });
    var inc = d.incident(i.incident_uuid), svc = d.service(i.service_uuid), v = d.vendor(inc.vendor_uuid), st = i.investigation_state, can = d.role !== 'viewer', editable = can && (st === 'open' || st === 'confirmed');
    var items = d.get('evidence_item').filter(function (x) { return x.investigation_uuid === i.uuid; });
    function set(k) { return function (x) { var n = Object.assign({}, f); n[k] = x; s[1](n); }; }
    function setE(k) { return function (x) { var n = Object.assign({}, e); n[k] = x; es[1](n); }; }
    function save(key, extra, done) {
      act.run(key, function () {
        if (key === 'confirm' && !f.sum.trim()) throw new Error('Write the customer impact summary before you confirm the impact.');
        return client.updateObject('investigation', i.uuid, Object.assign({ customer_impact_summary: f.sum, internal_blast_radius_notes: f.blast, escalation_notes: f.esc }, extra)).then(function () { showToast(done, 'success'); return d.load(['investigation']); });
      });
    }
    function addEvidence(x) {
      x.preventDefault();
      ev.run('add', function () {
        if (e.url && !safeHref(e.url)) throw new Error('The link has to start with https:// or http://.');
        return client.createObject('evidence_item', { name: 'evidence-' + i.uuid.slice(0, 8) + '-' + Date.now(), display_name: label(e.kind), parent_type: 'tenant', investigation_uuid: i.uuid, owner_username: i.owner_username, kind: e.kind, summary: e.summary, observed_at: new Date().toISOString(), reference_url: e.url || undefined })
          .then(function () { es[1](e0); showToast('Evidence added.', 'success'); return d.load(['evidence_item']); });
      });
    }
    return h('div', { className: 'stack' }, h(Head, { title: (svc.display_name || 'Service') + ': ' + (inc.title || i.display_name), back: ['#/services', 'Services and investigations'], sub: h('span', { className: 'row' }, h(Tag, { v: st }), 'Owned by ' + i.owner_username) }),
      h('div', { className: 'two' },
        h('div', { className: 'stack' },
          h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Impact'),
            editable ? h(F, null,
              h(Field, { label: 'Customer impact summary', as: 'textarea', value: f.sum, onChange: set('sum'), hint: 'Required to confirm. Viewers can read it.', input: { placeholder: 'What customers saw, how many, and for how long' } }),
              h(Field, { label: 'Blast radius notes', optional: true, as: 'textarea', value: f.blast, onChange: set('blast'), hint: 'Internal. Viewers never receive this field.' }),
              h(Field, { label: 'Escalation notes', optional: true, as: 'textarea', value: f.esc, onChange: set('esc'), hint: 'Internal. Viewers never receive this field.' }),
              act.error ? h(Note, { tone: 'bad' }, act.error) : null,
              h('div', { className: 'row' },
                st === 'open' ? h(Btn, { kind: 'pri', busy: act.busy === 'confirm', onClick: function () { save('confirm', { impact_confirmed: true, investigation_state: 'confirmed' }, 'Impact confirmed.'); } }, 'Confirm impact') : null,
                h(Btn, { busy: act.busy === 'save', onClick: function () { save('save', {}, 'Notes saved.'); } }, 'Save notes'),
                h(Btn, { busy: act.busy === 'dismiss', onClick: function () { save('dismiss', { investigation_state: 'dismissed', impact_confirmed: false }, 'Marked as no impact.'); } }, 'Mark as no impact')))
              : h(F, null, h(Facts, { items: [['Customer impact', h('span', { className: 'prose' }, i.customer_impact_summary || 'Not written yet')], can ? ['Blast radius (internal)', h('span', { className: 'prose' }, i.internal_blast_radius_notes || 'None')] : null, can ? ['Escalation (internal)', h('span', { className: 'prose' }, i.escalation_notes || 'None')] : null] }),
                act.error ? h(Note, { tone: 'bad' }, act.error) : null,
                can && st === 'dismissed' ? h('div', null, h(Btn, { busy: act.busy === 'reopen', onClick: function () { save('reopen', { investigation_state: 'open' }, 'Investigation reopened.'); } }, 'Reopen')) : null,
                can && st === 'packet_submitted' ? h('p', { className: 'small muted' }, 'Locked while a packet exists. After a rejection an admin can reopen it.') : null)),
          can ? h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Evidence'),
            items.length ? h('ul', { className: 'list' }, items.map(function (x) {
              return h('li', { key: x.uuid, className: 'row between', style: { alignItems: 'flex-start', flexWrap: 'nowrap' } }, h('div', { className: 'tight', style: { minWidth: 0 } }, h('h3', null, label(x.kind)), h('span', { className: 'prose' }, x.summary), h('span', { className: 'small muted' }, when(x.observed_at)), safeHref(x.reference_url) ? h('a', { className: 'small', href: x.reference_url, target: '_blank', rel: 'noopener noreferrer' }, 'Open reference ↗') : null),
                d.role === 'admin' && editable ? h(Btn, { sm: true, kind: 'danger', busy: ev.busy === x.uuid, 'aria-label': 'Remove evidence: ' + label(x.kind), onClick: function () { ev.run(x.uuid, function () { return client.deleteObject('evidence_item', x.uuid).then(function () { return d.load(['evidence_item']); }); }); } }, 'Remove') : null);
            })) : h('p', { className: 'muted' }, 'No evidence attached yet.'),
            editable ? h('form', { className: 'stack', onSubmit: addEvidence },
              h(Field, { label: 'Kind', as: 'select', value: e.kind, onChange: setE('kind'), options: EVIDENCE_KINDS }),
              h(Field, { label: 'What it shows', required: true, as: 'textarea', value: e.summary, onChange: setE('summary') }),
              h(Field, { label: 'Link', optional: true, value: e.url, onChange: setE('url'), input: { type: 'url', placeholder: 'https://' } }),
              ev.error ? h(Note, { tone: 'bad' }, ev.error) : null, h('div', null, h(Btn, { type: 'submit', busy: ev.busy === 'add' }, 'Add evidence'))) : null) : null),
        h('div', { className: 'stack' },
          h('section', { className: 'card' }, h('h2', null, 'Vendor incident'), h(Facts, { items: [['Vendor', v.display_name || 'Unknown'], ['Impact', h(Tag, { v: inc.impact || 'none' })], ['Started', when(inc.started_at)], ['Resolved', inc.resolved_at ? when(inc.resolved_at) : 'Still open'], ['Duration', duration(inc.duration_minutes)]] }), h('p', { style: { marginTop: 12 } }, h('a', { href: '#/incident/' + inc.uuid }, 'Open the incident'))),
          can ? h(SubmitPacket, { desk: d, inv: i, inc: inc, vendor: v }) : null)));
  }

  function SubmitPacket(p) {
    var d = p.desk, i = p.inv, terms = !!p.vendor.contract_on_file, act = useAction(), s = React.useState({ sum: '', credit: false, fail: false }), f = s[0], o = React.useState(null), out = o[0];
    var past = d.get('packet_submission').filter(function (x) { return x.investigation_uuid === i.uuid; }), closed = !!p.inc.resolved_at;
    function set(k) { return function (x) { var n = Object.assign({}, f); n[k] = x; s[1](n); }; }
    function submit(x) {
      x.preventDefault();
      o[1](null);
      act.run('submit', function () {
        var rec = { name: 'submission-' + i.uuid.slice(0, 8) + '-' + Date.now(), display_name: i.display_name, parent_type: 'tenant', investigation_uuid: i.uuid, owner_username: i.owner_username, evidence_summary: f.sum || i.customer_impact_summary || '', request_sla_credit: f.credit && terms };
        if (d.role === 'admin' && f.fail) rec.simulate_downstream_failure = true;
        return client.createObject('packet_submission', rec).then(function (r) {
          return client.waitForRecord('packet_submission', r.uuid || (r.data && r.data.uuid), function (y) { return y.submission_status && y.submission_status !== 'pending'; }, { timeoutMs: 45000 });
        }).then(function (r) {
          o[1](r.status === 'done' ? r.record : { submission_status: 'pending' });
          return d.load(READS[d.role].filter(function (t) { return t !== 'vendor' && t !== 'vendor_incident'; }));
        });
      });
    }
    return h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Evidence packet'),
      i.investigation_state === 'packet_submitted' ? h('p', { className: 'muted' }, 'A packet exists for this investigation. ', h('a', { href: '#/packets' }, 'See its status')) :
      i.investigation_state === 'dismissed' ? h('p', { className: 'muted' }, 'This incident was marked as no impact, so there is nothing to submit.') :
      h('form', { className: 'stack', onSubmit: submit },
        i.investigation_state === 'open' ? h(Note, { tone: 'warn' }, 'Impact is not confirmed yet. The desk will refuse a packet until it is.') : null,
        h(Field, { label: 'Evidence summary', as: 'textarea', value: f.sum, onChange: set('sum'), hint: 'Left empty, the customer impact summary is used.' }),
        h(Check, { label: 'Request an SLA credit', checked: f.credit && terms && closed, disabled: !terms || !closed, onChange: set('credit'), hint: !terms ? 'Not available: no contract terms are on file for this vendor.' : !closed ? 'Not available until the vendor resolves the incident.' : 'The desk estimates the credit from the contract terms an admin entered.' }),
        d.role === 'admin' ? h(Check, { label: 'Simulate a failure in the last step', checked: f.fail, onChange: set('fail'), hint: 'Admin test. Every change is rolled back and nothing reaches the approval queue.' }) : null,
        act.error ? h(Note, { tone: 'bad' }, act.error) : null,
        h(Btn, { kind: 'pri', type: 'submit', busy: act.busy === 'submit' }, 'Submit packet for approval')),
      out ? h(Note, { tone: out.submission_status === 'submitted' ? 'good' : out.submission_status === 'refused' || out.submission_status === 'needs_attention' ? 'bad' : 'warn' }, out.submission_status === 'pending' ? 'Still processing. Reload the page in a minute to see the result.' : label(out.submission_status) + '. ' + (out.refusal_reason || 'The packet is waiting for an admin.')) : null,
      past.length ? h('div', null, h('h3', { style: { marginBottom: 8 } }, 'Earlier requests'), h('ul', { className: 'list' }, past.map(function (x) { return h('li', { key: x.uuid, className: 'tight' }, h('div', { className: 'row' }, h(Tag, { v: x.submission_status, text: x.submission_status === 'pending' ? 'Processing' : null }), h('span', { className: 'small muted' }, when(x.created_at))), x.refusal_reason ? h('span', { className: 'small' }, x.refusal_reason) : null); }))) : null);
  }

  // ── Packets, approval and audit ───────────────────────────────────────────────────────────
  function Packets(p) {
    var d = p.desk, list = d.get('claim_packet'), failed = d.get('packet_submission').filter(function (x) { return ['refused', 'compensated', 'needs_attention'].indexOf(x.submission_status) >= 0; }), log = d.get('audit_entry');
    return h('div', { className: 'stack' }, h(Head, { title: d.role === 'admin' ? 'Packets and approval queue' : 'My evidence packets', sub: d.role === 'admin' ? 'Decide on waiting packets and publish approved ones to viewers.' : 'An admin decides on every packet you submit.' }),
      list.length ? h(Table, { label: 'Evidence packets', rows: list.slice().sort(function (a, b) { return (a.status === 'pending' ? 0 : 1) - (b.status === 'pending' ? 0 : 1); }), cols: [
        { t: 'Packet', c: function (x) { return h('a', { href: '#/packets/' + x.uuid }, x.subject); } },
        { t: 'Service', c: function (x) { return x.description || ''; } },
        { t: 'Decision', c: function (x) { return h(Tag, { v: x.status }); } },
        { t: 'Viewers', c: function (x) { return x.published_for_viewer === 'yes' ? 'Published' : 'Not published'; } },
        { t: 'Credit estimate', r: true, c: function (x) { return x.estimated_credit_usd === null || x.estimated_credit_usd === undefined ? 'Not requested' : usd(x.estimated_credit_usd); } },
        { t: 'Submitted by', c: function (x) { return h('span', { className: 'small' }, x.owner_username); } }] })
        : h(Empty, { title: 'No packets yet', text: 'A packet appears here once a confirmed investigation is submitted.' }),
      h('section', { className: 'card' }, h('h2', null, 'Refused and rolled back requests'), failed.length ? h('ul', { className: 'list' }, failed.slice(0, 30).map(function (x) { return h('li', { key: x.uuid, className: 'tight' }, h('div', { className: 'row' }, h(Tag, { v: x.submission_status }), h('a', { href: '#/investigation/' + x.investigation_uuid }, x.display_name)), h('span', null, x.refusal_reason), h('span', { className: 'small muted' }, x.owner_username + ', ' + when(x.created_at))); })) : h('p', { className: 'muted' }, 'No request was refused or rolled back.')),
      d.role === 'admin' ? h('section', { className: 'card' }, h('h2', null, 'Audit log'), log.length ? h('ul', { className: 'list' }, log.slice(0, 50).map(function (x) { return h('li', { key: x.uuid }, h('strong', null, label(x.action)), ' ', x.details, h('div', { className: 'small muted' }, (x.recorded_by || x.actor || 'Workflow') + ', ' + when(x.created_at))); })) : h('p', { className: 'muted' }, 'Submissions, decisions and contract changes are recorded here.')) : null);
  }
  function PacketPage(p) {
    var d = p.desk, x = by(d.get('claim_packet'), p.id), notes = React.useState(''), act = useAction();
    if (!x) return h(Missing, { what: 'packet', back: d.role === 'viewer' ? '#/published' : '#/packets' });
    var inc = d.incident(x.incident_uuid), inv = by(d.get('investigation'), x.investigation_uuid), admin = d.role === 'admin', pub = x.published_for_viewer === 'yes', T = ['claim_packet', 'investigation', 'audit_entry'];
    var items = d.get('evidence_item').filter(function (e) { return e.investigation_uuid === x.investigation_uuid; });
    function decide(kind) {
      act.run(kind, function () {
        if (kind === 'reject' && !notes[0].trim()) throw new Error('Write a note so the service owner knows what to change.');
        return client.transactional.approval[kind === 'approve' ? 'approveStep' : 'rejectStep'](x.uuid, notes[0]).then(function (r) {
          if (r && r.success === false) throw new Error(r.user_message || r.error || 'The decision was not saved.');
          return audit('claim_packet', x.uuid, kind === 'approve' ? 'packet_approved' : 'packet_rejected', x.subject);
        }).then(function () { showToast(kind === 'approve' ? 'Packet approved.' : 'Packet rejected.', 'success'); return d.load(T); });
      });
    }
    function publish() {
      act.run('publish', function () {
        return client.updateObject('claim_packet', x.uuid, { published_for_viewer: pub ? 'no' : 'yes' }).then(function () { return audit('claim_packet', x.uuid, pub ? 'packet_unpublished' : 'packet_published', x.subject); })
          .then(function () { showToast(pub ? 'Viewers no longer see this packet.' : 'Published to viewers.', 'success'); return d.load(T); });
      });
    }
    function reopen() {
      act.run('reopen', function () {
        return client.updateObject('investigation', inv.uuid, { investigation_state: 'confirmed', packet_round: (inv.packet_round || 1) + 1 }).then(function () { return audit('investigation', inv.uuid, 'investigation_reopened', x.subject); })
          .then(function () { showToast('The owner can submit a new packet.', 'success'); return d.load(T); });
      });
    }
    return h('div', { className: 'stack' }, h(Head, { title: x.subject, back: d.role === 'viewer' ? ['#/published', 'Published packets'] : ['#/packets', 'Packets'], sub: h('span', { className: 'row' }, h(Tag, { v: x.status }), x.description, d.role === 'viewer' ? null : h('span', null, pub ? 'Published to viewers' : 'Not published')) }),
      h('div', { className: 'two' }, h('div', { className: 'stack' },
        h('section', { className: 'card' }, h('h2', null, 'Evidence summary'), h('p', { className: 'prose' }, x.evidence_summary || 'No summary was written.')),
        h('section', { className: 'card' }, h('h2', null, 'Vendor incident'), h(Facts, { items: [['Vendor', d.vendor(x.vendor_uuid).display_name || 'Unknown'], ['Started', when(inc.started_at)], ['Resolved', inc.resolved_at ? when(inc.resolved_at) : 'Still open'], ['Duration', duration(inc.duration_minutes)], ['Source', safeHref(inc.source_url) ? h('a', { href: inc.source_url, target: '_blank', rel: 'noopener noreferrer' }, 'Vendor status page ↗') : 'Not linked']] })),
        d.role === 'viewer' ? null : h('section', { className: 'card' }, h('h2', null, 'Attached evidence'), items.length ? h('ul', { className: 'list' }, items.map(function (e) { return h('li', { key: e.uuid, className: 'tight' }, h('h3', null, label(e.kind)), h('span', { className: 'prose' }, e.summary), safeHref(e.reference_url) ? h('a', { className: 'small', href: e.reference_url, target: '_blank', rel: 'noopener noreferrer' }, 'Open reference ↗') : null); })) : h('p', { className: 'muted' }, 'No evidence items were attached.'))),
        d.role === 'viewer' ? null : h('div', { className: 'stack' },
          h('section', { className: 'card' }, h('h2', null, 'SLA credit'), x.estimated_credit_usd === null || x.estimated_credit_usd === undefined ? h('p', { className: 'muted' }, 'No credit was requested with this packet.') : h('div', { className: 'tight' }, h('span', { className: 'num', style: { fontSize: 26, fontWeight: 600 } }, usd(x.estimated_credit_usd)), h('span', { className: 'small muted' }, 'Estimated from the contract terms. The vendor makes the final decision.'), x.commercial_notes ? h('p', { className: 'small' }, x.commercial_notes) : null)),
          x.decision_notes ? h('section', { className: 'card' }, h('h2', null, 'Decision note'), h('p', { className: 'prose' }, x.decision_notes)) : null,
          act.error ? h(Note, { tone: 'bad' }, act.error) : null,
          admin && x.status === 'pending' ? h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Your decision'), h(Field, { label: 'Note', as: 'textarea', value: notes[0], onChange: notes[1], hint: 'Required when you reject.' }),
            h('div', { className: 'row' }, h(Btn, { kind: 'pri', busy: act.busy === 'approve', disabled: !!act.busy, onClick: function () { decide('approve'); } }, 'Approve'), h(Btn, { kind: 'danger', busy: act.busy === 'reject', disabled: !!act.busy, onClick: function () { decide('reject'); } }, 'Reject')), h('p', { className: 'small muted' }, 'A decision is final.')) : null,
          admin && x.status === 'approved' ? h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Viewers'), h('p', { className: 'muted' }, pub ? 'Viewers can read this packet without its credit estimate or decision note.' : 'Viewers cannot see this packet yet.'), h('div', null, h(Btn, { kind: pub ? '' : 'pri', busy: act.busy === 'publish', onClick: publish }, pub ? 'Stop publishing' : 'Publish to viewers'))) : null,
          admin && x.status === 'rejected' && inv && inv.investigation_state === 'packet_submitted' && x.name === ('packet-' + inv.uuid + '-r' + (inv.packet_round || 1)) ? h('section', { className: 'card stack' }, h('h2', { style: { margin: 0 } }, 'Another try'), h('p', { className: 'muted' }, 'Reopening unlocks the investigation so its owner can submit a new packet.'), h('div', null, h(Btn, { busy: act.busy === 'reopen', onClick: reopen }, 'Reopen investigation'))) : null)));
  }

  function Published(p) {
    var d = p.desk, list = d.get('claim_packet').filter(function (x) { return x.published_for_viewer === 'yes' && x.status === 'approved'; });
    return h('div', { className: 'stack' }, h(Head, { title: 'Published reliability view', sub: 'Approved evidence packets an admin has shared with viewers.' }),
      list.length ? h('div', { className: 'grid' }, list.map(function (x) {
        var i = d.incident(x.incident_uuid);
        return h('article', { className: 'card tight', key: x.uuid }, h('h2', null, h('a', { href: '#/packets/' + x.uuid }, x.subject)), h('span', { className: 'small muted' }, (x.description ? x.description + ', ' : '') + when(i.started_at) + ', ' + duration(i.duration_minutes)), h('p', { className: 'prose' }, x.evidence_summary));
      })) : h(Empty, { title: 'Nothing published yet', text: 'Packets appear here after an admin approves and publishes them.' }));
  }

  function Assistant() {
    var on = typeof AIChatPanelInline === 'function' || typeof AIChatPanel === 'function';
    var ep = React.useState(0), epoch = ep[0], setEpoch = ep[1];
    var chatKey = (me() || 'anon') + ':' + epoch;
    function resetChat() { clearAiChatStorage(); setEpoch(function (n) { return n + 1; }); }
    return h('div', { className: 'stack' }, h(Head, { title: 'Ask the desk', sub: 'Questions run with your own access, so the answers only use records you can read.' },
      on ? h(Btn, { onClick: resetChat }, 'Clear chat') : null),
      on ? h('div', { className: 'card', style: { padding: 0, height: 'min(640px,72vh)', overflow: 'hidden', position: 'relative' } }, typeof AIChatPanelInline === 'function' ? h(AIChatPanelInline, { key: chatKey, greeting: 'Ask about vendor incidents, investigations or packets.' }) : h(AIChatPanel, { key: chatKey, isOpen: true, inline: true, onClose: function () { } }))
        : h(Empty, { title: 'The assistant is not available', text: 'This workspace does not include it. Every record is still on the other pages.' }));
  }
  function Missing(p) { return h('div', null, h(Head, { title: 'Not found' }), h(Empty, { title: 'This ' + p.what + ' is not available', text: 'It may have been removed, or your role cannot open it.' }, h('a', { className: 'btn', href: p.back }, 'Go back'))); }

  // ── Settings (owned by the SDK) ───────────────────────────────────────────────────────────
  function useCanViewSettings() {
    var s = React.useState(false);
    React.useEffect(function () {
      var S = window.SuperoSettings;
      return S && S.subscribe ? S.subscribe(s[1]) : undefined;
    }, []);
    return s[0];
  }
  function SettingsPage() {
    var host = React.useRef(null);
    React.useEffect(function () {
      var S = window.SuperoSettings;
      return S && S.mount ? S.mount(host.current) : undefined;
    }, []);
    return h('div', { ref: host });
  }

  // ── Signed-in layout ──────────────────────────────────────────────────────────────────────
  function Nav(p) {
    var settings = useCanViewSettings(), r = role(), top = p.route.split('/')[1] || '';
    var links = [['#/', 'Incident board', ['', 'incident']], ['#/vendors', 'Vendors and sync', ['vendors', 'vendor']], ['#/services', r === 'owner' ? 'My services' : 'Services', ['services', 'investigation']]];
    if (r !== 'viewer') links.push(['#/packets', r === 'admin' ? 'Approval queue' : 'My packets', ['packets']]);
    links.push(['#/published', 'Published view', r === 'viewer' ? ['published', 'packets'] : ['published']], ['#/assistant', 'Ask the desk', ['assistant']], ['#/help', 'Help', ['help']]);
    if (settings) links.push(['#/settings', 'Settings', ['settings']]);
    return h('nav', { id: 'ed-nav', className: 'side' + (p.open ? ' open' : ''), 'aria-label': 'Main' }, h('div', { className: 'brand' }, APP),
      links.map(function (l) { return h('a', { key: l[0], href: l[0], 'aria-current': l[2].indexOf(top) >= 0 ? 'page' : undefined, onClick: p.close }, l[1]); }),
      h('div', { className: 'who' }, me(), h('br'), r === 'admin' ? 'Admin' : r === 'viewer' ? 'Viewer' : 'Service owner', h('button', { type: 'button', className: 'link', style: { padding: '8px 0', textDecoration: 'underline' }, onClick: function () { clearAiChatStorage(); client.logout(); p.onOut(); } }, 'Sign out')));
  }
  function Footer(p) {
    return h('footer', { className: 'foot' }, p.out ? h('a', { href: '#/login' }, 'Sign in') : null, h('a', { href: '#/help' }, 'Help'), h('a', { href: '#/terms' }, 'Terms'), h('a', { href: '#/privacy' }, 'Privacy'),
      h('a', { href: 'https://www.supero.dev', 'data-supero-attribution': '', target: '_blank', rel: 'noopener noreferrer', style: { color: 'inherit' } }, 'Built with Supero'));
  }
  function Pages(p) {
    var d = p.desk, r = p.route.replace(/^#\/?/, '').split('/'), id = r[1];
    if (r[0] === 'help') return h(Help);
    if (r[0] === 'terms') return h(Terms);
    if (r[0] === 'privacy') return h(Privacy);
    if (r[0] === 'settings') return h('div', null, h(Head, { title: 'Settings' }), h(SettingsPage));
    if (r[0] === 'assistant') return h(Assistant);
    if (d.error && !d.ready) return h(Empty, { title: 'The records could not be loaded', text: d.error }, h(Btn, { onClick: d.reload }, 'Try again'));
    if (!d.ready) return h('p', { className: 'muted', role: 'status' }, 'Loading records…');
    if (r[0] === '' || r[0] === 'login') return h(Board, { desk: d });
    if (r[0] === 'incident') return h(IncidentPage, { desk: d, id: id, key: id });
    if (r[0] === 'vendors') return h(Vendors, { desk: d });
    if (r[0] === 'vendor') return d.role !== 'admin' ? h(Missing, { what: 'page', back: '#/' }) : h(ContractPage, { desk: d, id: id, key: id });
    if (r[0] === 'services') return h(Services, { desk: d });
    if (r[0] === 'investigation') return h(InvestigationPage, { desk: d, id: id, key: id });
    if (r[0] === 'packets') return id ? h(PacketPage, { desk: d, id: id, key: id }) : d.role === 'viewer' ? h(Published, { desk: d }) : h(Packets, { desk: d });
    if (r[0] === 'published') return h(Published, { desk: d });
    return h(Missing, { what: 'page', back: '#/' });
  }
  function Workspace(p) {
    var desk = useDesk(), m = React.useState(false);
    React.useEffect(function () {
      if (client.registerTransactionalExtensions) client.registerTransactionalExtensions({ approval: ['claim_packet', 'approval_step'], notification: 'desk_notification' });
    }, []);
    return h('div', { className: 'ed' }, h('a', { className: 'skip', href: '#ed-main', onClick: function (e) { e.preventDefault(); document.getElementById('ed-main').focus(); } }, 'Skip to content'),
      h('div', { className: 'topbar' }, h('span', null, APP), h('button', { type: 'button', className: 'btn sm', 'aria-expanded': m[0], 'aria-controls': 'ed-nav', 'data-supero-settings-link': '', onClick: function () { m[1](!m[0]); } }, m[0] ? 'Close menu' : 'Menu')),
      h('div', { className: 'shell' }, h(Nav, { route: p.route, open: m[0], close: function () { m[1](false); }, onOut: p.onOut }),
        h('div', { className: 'main' }, h('main', { id: 'ed-main', tabIndex: -1, style: { outline: 'none' } }, h(SuperoRegionBoundary, { resetKey: p.route }, h(Pages, { desk: desk, route: p.route }))), h(Footer))));
  }

  // ── Signed-out pages ──────────────────────────────────────────────────────────────────────
  function Public(p) {
    return h('div', { className: 'ed' }, h('div', { className: 'pub' }, h('header', { className: 'row between' }, h('a', { href: '#/', style: { fontWeight: 600, fontSize: 17, color: 'inherit', textDecoration: 'none' } }, APP), h('nav', { className: 'row', 'aria-label': 'Main' }, h('a', { href: '#/help' }, 'Help'), h('a', { className: 'btn sm', href: '#/login' }, 'Sign in'))), h('main', null, p.children), h(Footer, { out: true })));
  }
  function Landing() {
    React.useEffect(function () { document.title = APP; }, []);
    function sample(t, s, tag, dur) { return { uuid: t, t: t, s: s, tag: tag, dur: dur }; }
    return h(Public, null,
      h('section', { className: 'hero' }, h('div', null, h('h1', null, 'Vendor outage evidence for SRE and FinOps teams'), h('p', null, 'Read incidents from your vendors\u2019 public status pages, record what each one did to your services, and send a reviewed packet when a credit is due.'),
        h('div', { className: 'row' }, h('a', { className: 'btn pri', href: '#/login' }, 'Sign in'), h('a', { className: 'btn', href: 'mailto:' + SUPPORT + '?subject=Access%20to%20the%20SLA%20Evidence%20Desk' }, 'Request access'))),
        h('figure', { style: { margin: 0 } }, h(Table, { label: 'Example of the incident board', rows: [sample('Elevated API error rates', 'Checkout API', 'confirmed', '1h 42m'), sample('Delayed webhooks', 'Order sync', 'open', '35m'), sample('Dashboard login failures', 'Not investigated', 'dismissed', '18m')], cols: [{ t: 'Incident', c: function (x) { return h('div', { className: 'tight' }, h('strong', null, x.t), h('span', { className: 'small muted' }, x.s)); } }, { t: 'Duration', r: true, c: function (x) { return x.dur; } }, { t: 'Investigation', c: function (x) { return h(Tag, { v: x.tag }); } }] }), h('figcaption', { className: 'small muted', style: { marginTop: 8 } }, 'Example data'))),
      h('section', { className: 'band' }, h('h2', null, 'What it does'), h('div', { className: 'three' },
        [['Live incident sync', 'Reads any Statuspage v2 feed. GitHub, Cloudflare, OpenAI, Claude, Vercel and Snowflake are set up already.'], ['Impact investigations', 'Service owners confirm or dismiss the impact on their own services and attach logs, metrics and tickets.'], ['Reviewed packets', 'An admin approves or rejects each packet. A credit estimate exists only when contract terms are on file.']].map(function (x) { return h('div', { key: x[0] }, h('h3', null, x[0]), h('p', null, x[1])); }))),
      h('section', { className: 'band' }, h('h2', null, 'How it works'), h('ol', { className: 'three', style: { padding: 0, margin: 0, listStylePosition: 'inside' } },
        [['Sync the feeds', 'An admin reads the newest incidents from every vendor.'], ['Confirm the impact', 'The service owner writes what customers saw and adds proof.'], ['Submit the packet', 'The desk checks the request, then an admin decides on it.']].map(function (x) { return h('li', { key: x[0] }, h('strong', null, x[0]), h('p', null, x[1])); }))),
      h('section', { className: 'band' }, h('h2', null, 'What each role can do'), h('div', { className: 'three' },
        [['Admin', 'Syncs feeds, enters contract terms, decides on packets and publishes them.'], ['Service owner', 'Sees only their own services, investigations and packets.'], ['Viewer', 'Reads investigations and published packets, without internal notes or money.']].map(function (x) { return h('div', { key: x[0] }, h('h3', null, x[0]), h('p', null, x[1])); }))),
      h('section', { className: 'band doc' }, h('h2', { style: { marginTop: 0 } }, 'Common questions'), h('h3', null, 'How do I get an account?'), h('p', null, 'Accounts are created by your administrator. Use Request access to ask for one.'), h('h3', null, 'Does the desk file claims with vendors?'), h('p', null, 'No. It prepares the evidence and an estimate. You send the claim to the vendor yourself.'), h('h3', null, 'Who can see contract terms?'), h('p', null, 'Only admins. Service owners see whether terms are on file, and viewers do not see that either.')),
      h('section', { className: 'band row between' }, h('h2', { style: { margin: 0 } }, 'Already have an account?'), h('a', { className: 'btn pri', href: '#/login' }, 'Sign in')));
  }
  function DocPage(p) { return h('article', { className: 'doc' }, h(Head, { title: p.title }), p.children); }
  function Help() {
    function steps(t, xs) { return h(F, null, h('h3', { style: { marginTop: 14 } }, t), h('ol', null, xs.map(function (x) { return h('li', { key: x }, x); }))); }
    return h(DocPage, { title: 'Help' }, h('p', null, 'The desk collects vendor incidents, records their effect on your services and turns confirmed impact into a reviewed evidence packet.'),
      h('h2', null, 'Service owners'), steps('Investigate an incident', ['Add your service under My services.', 'Open an incident on the board and choose the service.', 'Write the customer impact summary and select Confirm impact, or mark it as no impact.', 'Add evidence such as log excerpts, metrics or tickets.']),
      steps('Submit a packet', ['Open the confirmed investigation.', 'Tick Request an SLA credit if the vendor has contract terms on file.', 'Submit. A refused request changes nothing and shows the reason.']),
      h('h2', null, 'Admins'), steps('Keep incidents current', ['Open Vendors and sync.', 'Select Sync All 6 Live Feeds, or sync one vendor.', 'Add another status page by its address.']),
      steps('Enter contract terms', ['Open Contract terms on a vendor.', 'Enter the annual value, the claim window and the credit tiers.', 'Save. Owners can now request a credit for that vendor.']),
      steps('Decide on a packet', ['Open the approval queue and pick a waiting packet.', 'Approve it, or reject it with a note.', 'Publish an approved packet to show it to viewers.']),
      h('h2', null, 'Viewers'), h('p', null, 'Viewers read incidents, investigations and published packets. Internal notes, credits and contract terms are never sent to them.'),
      h('h2', null, 'How the credit estimate works'), h('p', null, 'The desk takes the incident\u2019s length as a share of a 30-day month, finds the highest qualifying credit tier that uptime fell below, and applies its percentage to one twelfth of the annual contract value. It counts one incident at a time, so a vendor may calculate a different amount.'),
      h('h2', null, 'Accounts and support'), h('p', null, 'Ask your administrator for an account. For help, write to ', h('a', { href: 'mailto:' + SUPPORT }, SUPPORT), '.'));
  }
  function Terms() { return h(DocPage, { title: 'Terms of use' },
      h('p', null, 'This is template text. Your organisation should review it before the desk is used in production.'),
      h('h2', null, 'Use of the desk'),
      h('p', null, 'The desk is for people your administrator has given an account. Keep your sign-in details to yourself and record only information you may share with your organisation.'),
      h('h2', null, 'Estimates'),
      h('p', null, 'Credit amounts are estimates based on terms an admin entered. They are not legal or financial advice, and the vendor decides on every claim.'),
      h('h2', null, 'Vendor data'),
      h('p', null, 'Incident details come from public status pages and can be incomplete or change later.')); }
  function Privacy() { return h(DocPage, { title: 'Privacy' },
      h('p', null, 'This is template text. Your organisation should review it before the desk is used in production.'),
      h('h2', null, 'What is stored'),
      h('p', null, 'Your name, email address and role, and the services, investigations, evidence and packets you create.'),
      h('h2', null, 'Who can see it'),
      h('p', null, 'Admins see all records. Service owners see their own. Viewers see investigations without internal notes, and published packets without commercial details.'),
      h('h2', null, 'Outside services'),
      h('p', null, 'Records are stored on Supero. A sync sends a request from the admin\u2019s browser to each public status page. Questions you type under Ask the desk are processed by the platform\u2019s AI service.'),
      h('h2', null, 'Questions'),
      h('p', null, 'Write to ', h('a', { href: 'mailto:' + SUPPORT }, SUPPORT), ' to correct or delete your data.')); }

  function App() {
    var r = React.useState(window.location.hash || '#/'), route = r[0], a = React.useState(client.isAuthenticated()), authed = a[0];
    var lastUser = React.useRef(client.isAuthenticated() ? me() : '');
    React.useEffect(function () {
      var meta = document.querySelector('meta[name="description"]') || document.head.appendChild(Object.assign(document.createElement('meta'), { name: 'description' }));
      meta.setAttribute('content', 'Turns vendor outages into reviewed evidence packets for SRE and FinOps teams.');
    }, []);
    React.useEffect(function () {
      function onHash() { r[1](window.location.hash || '#/'); var el = document.getElementById('myapp-root'); if (el) el.scrollTop = 0; }
      function sync() {
        var ok = client.isAuthenticated();
        var cur = ok ? me() : '';
        if (!ok || cur !== lastUser.current) clearAiChatStorage();
        lastUser.current = cur;
        a[1](ok);
      }
      window.addEventListener('hashchange', onHash);
      window.addEventListener('supero:auth-changed', sync);
      window.addEventListener('supero:session-expired', sync);
      var n = 0, t = setInterval(function () { if (client.isAuthenticated()) { sync(); clearInterval(t); } else if (++n > 25) clearInterval(t); }, 150);
      return function () { window.removeEventListener('hashchange', onHash); window.removeEventListener('supero:auth-changed', sync); window.removeEventListener('supero:session-expired', sync); clearInterval(t); };
    }, []);
    var page, cfg = window.__SUPERO_CONFIG || {};
    if (authed) page = h(Workspace, { route: route, key: me(), onOut: function () { clearAiChatStorage(); lastUser.current = ''; a[1](false); window.location.hash = '#/'; } });
    else if (route === '#/help') page = h(Public, null, h(Help));
    else if (route === '#/terms') page = h(Public, null, h(Terms));
    else if (route === '#/privacy') page = h(Public, null, h(Privacy));
    else if (route === '#/' || route === '') page = h(Landing);
    else if (route === '#/forgot-password') page = h(ForgotPasswordPage, { appName: APP, appEmoji: cfg.appEmoji, onBack: function () { window.location.hash = '#/login'; }, onDone: function () { window.location.hash = '#/login'; } });
    else page = h(LoginPage, { appName: APP, appEmoji: cfg.appEmoji, tagline: 'Investigate vendor outages and review SLA evidence', signupMode: 'none', themeColor: '#0b5c56', onLogin: function () { clearAiChatStorage(); lastUser.current = me(); a[1](true); if (route === '#/login') window.location.hash = '#/'; }, onForgotPassword: function () { window.location.hash = '#/forgot-password'; }, onGoHome: function () { window.location.hash = '#/'; } });
    return h(ErrorBoundary, null, h(SuperoRegionBoundary, { resetKey: route }, page));
  }

  var root = null;
  function mount() {
    var pre = document.getElementById('supero-preloader');
    if (pre && pre.parentNode) pre.parentNode.removeChild(pre);
    var font = document.createElement('link'); font.rel = 'stylesheet';
    font.href = 'https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600&display=swap';
    var st = document.createElement('style'); st.textContent = CSS;
    document.head.appendChild(font); document.head.appendChild(st);
    var el = document.getElementById('myapp-root');
    if (!el) { el = document.createElement('div'); el.id = 'myapp-root'; document.body.appendChild(el); }
    if (!root) root = ReactDOM.createRoot(el);
    root.render(h(App));
  }
  function boot(n) { if (typeof React !== 'undefined' && typeof ReactDOM !== 'undefined') setTimeout(mount, 50); else if (n < 50) setTimeout(function () { boot(n + 1); }, 100); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { boot(0); }); else boot(0);
})();
