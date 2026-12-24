const $ = id => document.getElementById(id), money = v => Math.round(v).toLocaleString();
function make(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

function barRow(name, value, title) {
  const row = make('div', 'row'), track = make('div', 'track');
  row.tabIndex = 0; row.title = title; row.append(make('span', '', name), track, make('span', 'n', value));
  return [row, track];
}
function bars(el, entries, fmt, tip) {
  const max = Math.max(...entries.map(e => e[1]));
  el.replaceChildren(...entries.map(([k, v]) => {
    const [row, track] = barRow(k, fmt(v), tip(k, v)), bar = make('div', 'bar');
    bar.style.width = Math.max(0, 100 * v / max) + '%'; track.append(bar); return row;
  }));
}

// Cash raised, less each call on it, then what is left against what the limit wants left.
function cashFlow(el, r, full = 0) {       // full: a shared scale, so two charts can be compared
  if (!r.need) { el.replaceChildren(make('p', 'muted', 'No cash leaves in this scenario.')); return; }
  const left = r.sources - r.need, want = r.need * (D.limits.coverage - 1), room = left - want;
  const steps = [['Can raise in 30 days', 0, r.sources, '']];
  let at = r.sources;
  for (const [name, v] of [['Policyholder withdrawals', r.withdrawals], ['Interest rate swap margin', r.swaps], ['Currency hedge margin', r.fx]])
    if (v) { steps.push([name, at - v, at, 'out']); at -= v; }
  steps.push(['Left over', Math.min(0, left), Math.max(0, left), left < 0 ? 'bad' : ''], ['Limit wants left over', 0, want, 'want']);
  const low = Math.min(0, left), span = Math.max(r.sources, want, full) - low, x = v => 100 * (v - low) / span;
  const flow = make('div', 'flow');
  flow.append(...steps.map(([name, from, to, cls]) => {
    const v = cls === 'out' ? from - to : cls === 'bad' ? from : to;
    const [row, track] = barRow(name, money(v), `${name}: $${money(v)}mm`), bar = make('div', 'bar ' + cls), zero = make('div', 'zero');
    bar.style.left = x(from) + '%'; bar.style.width = x(to) - x(from) + '%'; zero.style.left = x(0) + '%';
    track.append(zero, bar); return row;
  }));
  const amount = `$${(room < 0 ? Math.ceil(-room) : Math.floor(room)).toLocaleString()}mm`;
  el.replaceChildren(make('p', 'answer' + (room < 0 ? ' no' : ''), (room < 0 ? `${amount} short of the cash limit` : `${amount} above the cash limit`)
    + (left < 0 ? ', and out of cash' : '')), flow);
}

function drawFunding() {
  const v = D.funding.map(f => f[1]), low = Math.min(0, ...v), span = Math.max(0, ...v) - low || 1, x = n => 100 * (n - low) / span + '%';
  $('funding').replaceChildren(...D.funding.map(([name, gain]) => {
    const [row, track] = barRow(name, gain.toFixed(1), `${name}: $${gain.toFixed(1)}mm a year`), bar = make('div', 'bar' + (gain < 0 ? ' loss' : '')), zero = make('div', 'zero');
    bar.style.position = 'absolute'; bar.style.left = x(Math.min(0, gain)); bar.style.width = 100 * Math.abs(gain) / span + '%'; zero.style.left = x(0);
    track.append(zero, bar); return row;
  }));
}

let picked = [D.worst_cash[D.deal_entity], D.deal_entity, 'coverage'];
function drawStress() {
  const stress = $('with-deal').checked ? D.with_deal : D.stress, head = make('thead'), top = make('tr'), names = make('tr'), body = make('tbody');
  top.append(make('td'), ...['Capital: RBC ratio', 'Cash: 30-day coverage'].map(t => { const h = make('th', '', t); h.colSpan = D.entities.length; h.scope = 'colgroup'; return h; }));
  names.append(make('td'), ...[0, 1].flatMap(() => D.entities.map(e => { const h = make('th', '', e.replace('Sample ', '')); h.scope = 'col'; return h; })));
  head.append(top, names);
  for (const [name, by] of Object.entries(stress)) {
    const row = make('tr'), h = make('th', '', name); h.scope = 'row'; row.append(h);
    for (const [key, unit, digits] of [['rbc', '%', 0], ['coverage', 'x', 2]]) for (const e of D.entities) {
      const v = by[e][key], cell = make('td');
      if (v == null) { cell.className = 'none'; cell.textContent = 'no outflow'; }
      else {
        const b = make('button', '', (v < D.limits[key] ? '\u25A0 ' : '') + v.toFixed(digits) + unit), gap = v / D.limits[key] - 1;
        b.type = 'button'; b.title = `${e}, ${name}: ${v.toFixed(digits)}${unit} against a ${D.limits[key]}${unit} limit`;
        b.style.background = `color-mix(in oklab, var(${gap < 0 ? '--critical' : '--series'}) ${Math.min(60, 120 * Math.abs(gap))}%, var(--mid))`;
        b.setAttribute('aria-pressed', picked.join() === [name, e, key].join());
        b.onclick = () => { picked = [name, e, key]; drawStress(); $('heat').querySelector('[aria-pressed=true]').focus(); };
        cell.append(b);
      }
      row.append(cell);
    }
    body.append(row);
  }
  $('heat').replaceChildren(head, body);
  $('flow-title').textContent = `30-day cash: ${picked[1]}, ${picked[0].toLowerCase().replace(/^(fx|cre) /, m => m.toUpperCase())}`;
  cashFlow($('flow'), stress[picked[0]][picked[1]]);
}

function drawReverse() {
  const x = v => 100 * v / D.max_scale + '%';
  $('reverse').replaceChildren(...D.reverse.filter(r => r[1] === $('reverse-entity').value).map(([name, , limit, fail]) => {
    const say = fail ? `fails at ${fail.toFixed(2)}x` : limit ? `holds to ${D.max_scale}x` : `no break to ${D.max_scale}x`;
    const [row, track] = barRow(name, say, `${name}: ${limit ? `limit breaks at ${limit.toFixed(2)}x` : 'no limit breaks'}, ${say}`);
    const one = make('div', 'limit'), link = make('div', 'link'); one.style.left = x(1); link.style.left = x(limit || 0); link.style.right = `calc(100% - ${x(fail || D.max_scale)})`;
    track.append(one);
    if (limit) track.append(link);
    for (const [v, cls] of [[limit, 'dot open'], [fail, 'dot']]) if (v) { const dot = make('i', cls); dot.style.left = x(v); track.append(dot); }
    return row;
  }));
}

function drawExposure() {
  const dim = $('dim').value, x = Object.entries(D.exposures[dim][$('entity').value]), total = x.reduce((a, b) => a + b[1], 0);
  if (!['naic', 'liquidity_tier'].includes(dim)) x.sort((a, b) => b[1] - a[1]);
  bars($('exposure'), x, money, (k, v) => `${k}: $${v.toLocaleString()}mm, ${(100 * v / total).toFixed(1)}%`);
}

const NOTES = { duration_gap: 'Largest contributors to asset duration, $mm lost per 1bp rise in rates.', top_issuer_pct: 'Largest issuers, book value in $mm.',
  rbc_ratio: 'Holdings using the most capital today, $mm before the size factor and diversification.' };
$('limits').onclick = event => {
  const cell = event.target.closest('button'); if (!cell) return;
  const { metric, entity } = cell.dataset;
  if (metric === 'stressed_liquidity') { picked = [D.worst_cash[entity], entity, 'coverage']; $('with-deal').checked = false; drawStress(); show('stress', true); $('flow-title').scrollIntoView({ block: 'center' }); return; }
  $('drill-title').textContent = `${entity}: ${cell.closest('tr').cells[0].firstChild.textContent}`;
  $('drill-note').textContent = NOTES[metric] || (metric === 'stressed_rbc_ratio' ? `Holdings losing the most in its worst scenario for capital (${D.worst_capital[entity].toLowerCase()}), $mm.` : 'Largest holdings counted, book value in $mm.');
  bars($('drill-rows'), D.drivers[metric][entity], v => v.toLocaleString(), (k, v) => `${k}: ${v.toLocaleString()}`);
  $('drill').showModal();
};

const tabs = [...document.querySelectorAll('[role=tab]')], panels = tabs.map(t => $(t.getAttribute('aria-controls')));
function show(id, record) {
  const i = Math.max(0, panels.findIndex(p => p.id === id));
  tabs.forEach((t, j) => { t.setAttribute('aria-selected', i === j); t.tabIndex = i === j ? 0 : -1; panels[j].style.display = i === j ? '' : 'none'; });
  if (record) { try { history.pushState(null, '', '#' + panels[i].id); } catch { /* embedded previews forbid it */ } scrollTo(0, 0); }
}
tabs.forEach((t, i) => {
  t.onclick = () => show(panels[i].id, true);
  t.onkeydown = e => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (step) { const next = tabs[(i + step + tabs.length) % tabs.length]; next.focus(); next.click(); } };
});
$('drill-close').onclick = () => $('drill').close();
document.querySelectorAll('.todo a, a[href="#overview"]').forEach(a => a.onclick = e => { e.preventDefault(); show(a.hash.slice(1), true); });
onpopstate = () => show(location.hash.slice(1));

const worst = D.worst_cash[D.deal_entity];
const worstAfter = Object.entries(D.with_deal).filter(([, by]) => by[D.deal_entity].need).sort((a, b) => a[1][D.deal_entity].coverage - b[1][D.deal_entity].coverage)[0][0];
const before = D.stress[worst][D.deal_entity], after = D.with_deal[worstAfter][D.deal_entity], full = Math.max(before.sources, after.sources);
cashFlow($('cash-before'), before, full); cashFlow($('cash-after'), after, full);
$('with-deal').onchange = drawStress; $('reverse-entity').onchange = drawReverse; $('entity').onchange = $('dim').onchange = drawExposure;
drawFunding(); drawStress(); drawReverse(); drawExposure(); show(location.hash.slice(1));

if (LIVE) {
  const form = $('what-if-form'), inputs = [...form.querySelectorAll('[type=range]')], pct = v => Math.round(100 * v) + '%', signed = v => (v > 0 ? '+' : '') + v + 'bp';
  const show = { lapse: pct, rate_bp: signed, baa_bp: signed, equity_fall: pct, usd_fall: pct, credit: v => v.toFixed(1) + 'x', credit_line: v => `$${money(v)}mm` };
  $('preset').append(...[...Object.keys(PRESETS), 'Custom'].map(n => new Option(n)));
  let result, latest = 0;
  const drawFlow = () => cashFlow($('what-if-flow'), result[$('what-if-entity').value]);
  async function run() {
    const mine = ++latest, request = { with_deal: form.elements.with_deal.checked };
    for (const i of inputs) { request[i.name] = +i.value; i.previousElementSibling.textContent = show[i.name](+i.value); }
    try {
      const reply = await fetch('/api/what-if', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request) }), body = await reply.json();
      if (mine !== latest) return;                       // a newer change is already on its way
      if (!reply.ok) throw Error(body.error);
      result = body; $('what-if-error').textContent = '';
    } catch (e) { if (mine === latest) $('what-if-error').textContent = `Not updated: ${e.message}. Check that app.py is still running.`; return; }
    const head = make('tr'), rows = D.entities.map(e => {
      const r = result[e], row = make('tr'), cell = (v, limit, unit, digits) => {
        const td = make('td'), state = v == null ? 'OK' : v < limit ? 'Breach' : limit / v >= .9 ? 'Warning' : 'OK';
        td.append(make('span', 's ' + state, v == null ? 'No outflow' : `${v.toFixed(digits)}${unit} ${state}`)); return td;
      };
      row.append(make('td', '', e), cell(r.rbc, D.limits.rbc, '%', 0), cell(r.coverage, D.limits.coverage, 'x', 2), make('td', 'n', money(r.loss))); return row;
    });
    head.append(make('th', '', 'Insurer'), make('th', '', `Capital (min ${D.limits.rbc}%)`), make('th', '', `30-day cash (min ${D.limits.coverage}x)`), make('th', 'n', 'Credit and stock losses'));
    $('what-if-table').replaceChildren(head, ...rows); drawFlow();
  }
  $('preset').onchange = () => { const p = PRESETS[$('preset').value]; if (p) { for (const i of inputs) if (i.name in p) i.value = p[i.name]; run(); } };
  form.oninput = e => { if (e.target.id === 'preset') return; if (e.target.name in Object.values(PRESETS)[0]) $('preset').value = 'Custom'; run(); };
  $('what-if-entity').onchange = drawFlow;
  $('preset').value = 'Combined crisis'; $('preset').onchange();
}
