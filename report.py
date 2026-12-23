"""Run everything and write output/: dashboard.html and sizer.html (interactive), memo.md (committee one-pager), hero.svg (README)."""
import json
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


def build():
    pos, liab, deriv, market, limits, exceptions = risk.load()
    metrics, stress = risk.measure(pos, liab, deriv, market)
    checks = risk.check_limits(metrics, limits)
    watch = risk.watchlist(pos)
    deal = load_deal()
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal["fields"])

    reverse = risk.reverse_stress(pos, liab, deriv, market, limits)
    shocked = stress.drop(index="Today", level="scenario")
    worst_rbc, worst_liq = shocked.rbc_ratio.idxmin(), shocked.liquidity_coverage.idxmin()
    exposures = {dim: {e: g.groupby(dim).book_value.sum().rename(index=str).round(1).to_dict()
                       for e, g in pos.groupby("legal_entity")} for dim in DIMENSIONS}
    context = dict(
        as_of=f"{risk.AS_OF:%B %d, %Y}", book=pos.book_value.sum(), entities=list(liab.index),
        lowest_rbc=metrics.rbc_ratio.min(), lowest_rbc_entity=metrics.rbc_ratio.idxmin(),
        worst_rbc=shocked.rbc_ratio.min(), worst_rbc_at=worst_rbc,
        worst_liq=shocked.liquidity_coverage.min(), worst_liq_at=worst_liq,
        checks=checks.to_dict("records"), breaches=checks[checks.status == "Breach"].to_dict("records"),
        exceptions=exceptions.to_dict("records"), watch=watch.to_dict("records"), watch_book=watch.book_value.sum(),
        stress=stress.reset_index().to_dict("records"), scenarios=risk.scenarios(market),
        reverse=reverse[reverse.limit_at <= risk.MAX_SCALE].to_dict("records"), reverse_total=len(reverse),
        max_scale=risk.MAX_SCALE, market=market.to_dict("records"), deal=deal, result=result, deal_rows=result["table"].to_dict("records"),
        dimensions=DIMENSIONS, sizer=sizer_data(pos, liab, deriv, market, limits), ratings=list(zip(risk.BOND, RATINGS)),
        chart_data=dict(exposures=exposures, rbc_limit=float(limits.set_index("metric").limit["stressed_rbc_ratio"]),
                        rbc={e: stress.xs(e, level="legal_entity").rbc_ratio.round(1).to_dict() for e in liab.index}))
    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, trim_blocks=True,
                      lstrip_blocks=True)
    env.policies["json.dumps_kwargs"] = {"sort_keys": False}      # keep scenario order in the chart
    env.filters["num"] = lambda value, what: f"{value:.{3 if 'coverage' in what else 2}f}"      # 1.497 is not 1.50
    plain = env.overlay(autoescape=False)
    out = HERE / "output"
    out.mkdir(exist_ok=True)
    (out / "dashboard.html").write_text(env.get_template("dashboard.html.j2").render(context))
    (out / "sizer.html").write_text(env.get_template("sizer.html.j2").render(context))
    (out / "hero.svg").write_text(env.get_template("hero.svg.j2").render(context))
    (out / "memo.md").write_text(plain.get_template("memo.md.j2").render(context))
    return context


if __name__ == "__main__":
    c = build()
    print(f"{len(c['breaches'])} limit breaches, {len(c['exceptions'])} data exceptions, {len(c['watch'])} watchlist names")
    print(f"Deal: ${c['deal']['fields']['amount_mm']:g}mm requested, ${c['result']['max_size']}mm fits within limits, "
          f"${ceil(c['result']['cash_short'])}mm more cash needed")
    print("Wrote dashboard.html, sizer.html, memo.md and hero.svg to output/")
