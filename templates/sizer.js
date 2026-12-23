// Adds one deal, funded from Treasuries, to totals exported by sizer.py. Mirrors add_deal and assess_deal in risk.py.
function sizeFactor(D, issuers) {
  let weighted = 0, left = issuers;
  for (const [band, weight] of D.size_bands) { weighted += Math.min(left, band) * weight; left -= Math.min(left, band); }
  return weighted / issuers;
}
function measureDeal(D, deal, amount) {
  const E = D.entities[deal.legal_entity], sold = amount / E.treasury_market, on = amount > 0;
  const unit = D.classes.indexOf(deal.asset_class) * D.naics.length + D.naics.indexOf(deal.naic);
  const book = E.book - E.treasury_book * sold + amount, isClo = deal.asset_class === 'CLO';
  const joins = { big_pct: '3456'.includes(deal.naic[0]), cre_pct: D.cre.includes(deal.asset_class),
    illiquid_pct: D.tiers[deal.asset_class] === 4, residual_alt_pct: false };
  const v = {};
  for (const k in joins) v[k] = 100 * (E.shares[k] + (joins[k] ? amount : 0)) / book;
  v.top_issuer_pct = 100 * Math.max(E.top_issuer, amount) / book;
  v.duration_gap = (E.years - E.treasury_years * sold + amount * deal.rate_duration) / E.market;
  const size = sizeFactor(D, E.issuers + (on ? 1 : 0));
  const cashFloor = D.limits.find(l => l.metric === 'stressed_liquidity').limit;
  let worstRbc = Infinity, worstCash = Infinity, cashShort = 0;
  const worst = {};
  let required;
  D.shocks.forEach((s, i) => {
    const e = E.stress[i], c1 = s.c1[unit] * amount, loss = s.loss[unit] * amount;
    const c1o = (e.bonds + (isClo ? 0 : c1)) * size + e.other + (isClo ? c1 : 0);
    let need = E.c4a + Math.sqrt((c1o + E.c3a) ** 2 + e.equity ** 2 + E.c2 ** 2);
    need += Math.max(0, D.operational_risk * need - E.c4a);
    const rbc = 100 * (E.tac - e.loss - loss) / need;
    if (i === 0) { v.rbc_ratio = rbc; required = need; return; }
    if (rbc < worstRbc) { worstRbc = rbc; worst.stressed_rbc_ratio = s.name; }
    const price = -deal.rate_duration * s.rate + deal.rate_duration ** 2 / 180 * s.rate ** 2 - deal.spread_duration * s.spread[unit];
    const left = Math.max(1 + price - s.loss[unit], 0) * amount;
    const cash = e.cash + (deal.credit_line || 0) - e.treasury_cash * sold + left * s.saleable[unit] * D.cash_share[D.tiers[deal.asset_class]];
    cashShort = Math.max(cashShort, cashFloor * e.need - cash);
    if (e.need > 0 && cash / e.need < worstCash) { worstCash = cash / e.need; worst.stressed_liquidity = s.name; }
  });
  v.stressed_rbc_ratio = worstRbc; v.stressed_liquidity = worstCash;
  const rows = D.limits.map(l => {
    const value = v[l.metric];
    const used = l.direction === 'max' ? Math.abs(value) / l.limit : value > 0 ? l.limit / value : Infinity;
    return { ...l, value, used, status: used > 1 ? 'Breach' : used >= 0.9 ? 'Warning' : 'OK', scenario: worst[l.metric] };
  });
  return { rows, required, cashShort };
}
function assessDeal(D, deal, cap) {
  const before = measureDeal(D, deal, 0), after = measureDeal(D, deal, deal.amount_mm);
  const blocking = m => m.rows.filter((r, i) => r.status === 'Breach' && r.used > before.rows[i].used + 1e-9);
  const most = Math.min(cap || Infinity, D.entities[deal.legal_entity].treasury_market);
  let maxSize = 0;
  for (let s = 25; s <= most && !blocking(measureDeal(D, deal, s)).length; s += 25) maxSize = s;
  const unit = D.classes.indexOf(deal.asset_class) * D.naics.length + D.naics.indexOf(deal.naic);
  const capital = (after.required - before.required) * D.limits.find(l => l.metric === 'rbc_ratio').limit / 100;
  return { before: before.rows, after: after.rows, blocking: blocking(after), maxSize, cashShort: after.cashShort,
    expectedLoss: D.expected_loss_bp[unit], added: after.required - before.required,
    spreadOnCapital: (deal.spread_bp - D.expected_loss_bp[unit]) / 100 * deal.amount_mm / capital };
}
