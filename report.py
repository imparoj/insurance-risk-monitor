"""Run everything and write output/: dashboard.html and sizer.html (interactive), memo.md (committee one-pager), hero.svg (README)."""
from math import ceil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

import risk
from deal_intake import load_deal
from sizer import sizer_data

HERE = Path(__file__).parent
DIMENSIONS = {"asset_class": "Asset class", "naic": "NAIC designation", "sector": "Sector", "geography": "Geography",
              "liquidity_tier": "Liquidity tier (1 = most liquid)", "currency": "Currency"}

RATINGS = "AAA AA+ AA AA- A+ A A- BBB+ BBB BBB- BB+ BB BB- B+ B B- CCC+ CCC CCC- D".split()


def cash_flows(stress):
    """What each scenario does to capital and cash, by scenario then entity, for the dashboard's charts."""
    cols = {"rbc_ratio": "rbc", "liquidity_coverage": "coverage", "loss": "loss", "liquid_sources": "sources",
            "withdrawals": "withdrawals", "swap_margin": "swaps", "fx_margin": "fx", "liquidity_need": "need"}
    t = stress[list(cols)].rename(columns=cols).astype(float).round(6)
    t = t.astype(object).where(t.notna(), None)                       # no outflow means no coverage ratio
    return {s: t.xs(s, level="scenario").to_dict("index") for s in t.index.unique("scenario")}


def drivers(pos, market, worst_capital):
    """The largest holdings behind each limit, by metric then entity: [label, amount]. Cash is explained by its own chart."""
    scenario = {s.name: s for s in risk.scenarios(market)}
    t10 = market.set_index("series").latest["DGS10"]
    grade, book = pos.naic.str[0], pos.book_value
    amount = {
        "big_pct": book.where(grade.isin(list("3456"))), "cre_pct": book.where(pos.asset_class.isin(risk.CRE)),
        "illiquid_pct": book.where(pos.liquidity_tier == 4),
        "residual_alt_pct": book.where(pos.naic.isin(["EQUITY", "RESIDUAL"])),
        "top_issuer_pct": book.where(pos.asset_class != "Treasury"),
        "duration_gap": pos.market_value * pos.rate_duration / 1e4,
        "rbc_ratio": risk.position_results(pos, risk.BASE, t10).c1}
    out = {}
    for entity, mine in pos.groupby("legal_entity"):
        loss = risk.position_results(mine, scenario[worst_capital[entity]], t10).loss
        for metric, values in (amount | {"stressed_rbc_ratio": loss}).items():
            values = values.reindex(mine.index).dropna()
            if metric == "top_issuer_pct":
                top = values.groupby(mine.issuer).sum().nlargest(8)
                rows = [[issuer, round(v, 1)] for issuer, v in top.items()]
            else:
                rows = [[f"{mine.position_id[i]} · {mine.issuer[i]} · {mine.asset_class[i]}, NAIC {mine.naic[i]}",
                         round(v, 3 if metric == "duration_gap" else 1)] for i, v in values.nlargest(8).items()]
            out.setdefault(metric, {})[entity] = rows
    return out


def render(name, context):
    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=not name.startswith("memo"),
                      trim_blocks=True, lstrip_blocks=True)
    env.policies["json.dumps_kwargs"] = {"sort_keys": False}      # keep scenario order in the charts
    env.filters["num"] = lambda value, what: f"{value:.{3 if 'coverage' in what else 2}f}"      # 1.497 is not 1.50
    return env.get_template(name).render(context)


def build():
    pos, liab, deriv, market, limits, exceptions = risk.load()
    metrics, stress = risk.measure(pos, liab, deriv, market)
    checks = risk.check_limits(metrics, limits)
    watch = risk.watchlist(pos)
    deal = load_deal()
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal["fields"])

    reverse = risk.reverse_stress(pos, liab, deriv, market, limits)
    funding = risk.compare_funding(pos, liab, deriv, market, limits, deal["fields"])
    with_deal = risk.measure(risk.add_deal(pos, deal["fields"]), liab, deriv, market)[1]
    shocked = stress.drop(index="Today", level="scenario")
    worst_rbc, worst_liq = shocked.rbc_ratio.idxmin(), shocked.liquidity_coverage.idxmin()
    worst_capital = {e: shocked.rbc_ratio.xs(e, level="legal_entity").idxmin() for e in liab.index}
    floor = limits.set_index("metric").limit
    exposures = {dim: {e: g.groupby(dim).book_value.sum().rename(index=str).round(1).to_dict()
                       for e, g in pos.groupby("legal_entity")} for dim in DIMENSIONS}
    context = dict(
        as_of=f"{risk.AS_OF:%B %d, %Y}", book=pos.book_value.sum(), entities=list(liab.index),
        lowest_rbc=metrics.rbc_ratio.min(), lowest_rbc_entity=metrics.rbc_ratio.idxmin(),
        worst_rbc=shocked.rbc_ratio.min(), worst_rbc_at=worst_rbc,
        worst_liq=shocked.liquidity_coverage.min(), worst_liq_at=worst_liq,
        limit_rows=sorted((g.to_dict("records") for _, g in checks.groupby("metric")), key=lambda g: -max(r["used"] for r in g)),
        checks=checks.to_dict("records"), breaches=checks[checks.status == "Breach"].to_dict("records"),
        exceptions=exceptions.to_dict("records"), watch=watch.to_dict("records"), watch_book=watch.book_value.sum(),
        stress=stress.reset_index().to_dict("records"), scenarios=risk.scenarios(market),
        reverse=reverse[reverse.limit_at <= risk.MAX_SCALE].to_dict("records"), reverse_total=len(reverse),
        max_scale=risk.MAX_SCALE, market=market.to_dict("records"), deal=deal, result=result, funding=funding, line_fee=risk.LINE_FEE, borrow_bp=risk.BORROW_SPREAD_BP,
        deal_rows=result["table"].to_dict("records"),
        dimensions=DIMENSIONS, sizer=sizer_data(pos, liab, deriv, market, limits), ratings=list(zip(risk.BOND, RATINGS)),
        chart_data=dict(
            exposures=exposures, limits=dict(rbc=float(floor["stressed_rbc_ratio"]), coverage=float(floor["stressed_liquidity"])),
            stress=cash_flows(stress), with_deal=cash_flows(with_deal), drivers=drivers(pos, market, worst_capital),
            worst_capital=worst_capital, entities=list(liab.index), deal_entity=deal["fields"]["legal_entity"],
            worst_cash={e: shocked.liquidity_coverage.xs(e, level="legal_entity").idxmin() for e in liab.index},
            max_scale=risk.MAX_SCALE, funding=[[f["name"], round(float(f["gain"]), 6)] for f in funding],
            reverse=[[r.scenario, r.legal_entity, *(round(x, 6) if x <= risk.MAX_SCALE else None for x in (r.limit_at, r.failure_at))]
                     for r in reverse.itertuples()]))
    out = HERE / "output"
    out.mkdir(exist_ok=True)
    for name in ("dashboard.html", "sizer.html", "hero.svg", "memo.md"):
        (out / name).write_text(render(f"{name}.j2", context))
    return context


if __name__ == "__main__":
    c = build()
    print(f"{len(c['breaches'])} limit breaches, {len(c['exceptions'])} data exceptions, {len(c['watch'])} watchlist names")
    print(f"Deal: ${c['deal']['fields']['amount_mm']:g}mm requested, ${c['result']['max_size']}mm fits within limits, "
          f"${ceil(c['result']['cash_short'])}mm more cash needed")
    print("Wrote dashboard.html, sizer.html, memo.md and hero.svg to output/")
