"""Challenge the model: change one assumption at a time and write output/validation.md."""
from pathlib import Path
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader

import risk
from deal_intake import load_deal

HERE = Path(__file__).parent


def scaled(mapping, by, cap=1.0):
    return {k: min(cap, v * by) for k, v in mapping.items()}


STANDARD_SCENARIOS = risk.scenarios


def without_combined_crisis(market):
    return [s for s in STANDARD_SCENARIOS(market) if s.name != "Combined crisis"]


CHALLENGES = [  # label, name in risk.py, replacement value
    ("Default rates doubled", "PD", scaled(risk.PD, 2)),
    ("Loss severity up by a quarter", "LGD", scaled(risk.LGD, 1.25)),
    ("Half of today's 30-day sale capacity", "SELLABLE_30D", scaled(risk.SELLABLE_30D, .5)),
    ("Only non-Treasury sale capacity halved", "SELLABLE_30D", scaled(risk.SELLABLE_30D, .5) | {1: 1.0}),
    ("Sale haircuts doubled", "SALE_HAIRCUT", scaled(risk.SALE_HAIRCUT, 2)),
    ("Downgrades cut sale capacity twice as much", "DOWNGRADE_SALE_CUT", .5),
    ("Combined crisis scenario left out", "scenarios", without_combined_crisis),
    ("No market freeze when spreads widen", "FREEZE_PER_100BP", 0.0),
    ("Market freeze at the 2008 full-year rate", "FREEZE_PER_100BP", .047),
    ("Market freeze twice as strong", "FREEZE_PER_100BP", .22),
    ("Whole refinancing shortfall lost", "REFI_DEFAULT", 1.0),
    ("No portfolio size factor", "SIZE_BANDS", [(float("inf"), 1.0)]),
    ("No thin-tranche CLO surcharge", "THIN_CLO_SURCHARGE", 0.0),
]


def results():
    pos, liab, deriv, market, limits, _ = risk.load()
    deal = load_deal()["fields"]

    def run(label, book=pos):
        metrics, stress = risk.measure(book, liab, deriv, market)
        result = risk.assess_deal(book, liab, deriv, market, limits, deal)
        return dict(label=label, rbc=metrics.rbc_ratio.min(), stressed=metrics.stressed_rbc_ratio.min(),
                    liquidity=metrics.stressed_liquidity.min(),
                    breaches=int((risk.check_limits(metrics, limits).status == "Breach").sum()),
                    max_size=result["max_size"], cash=result["cash_short"])

    rows = [run("**Model as built**")]
    for label, name, value in CHALLENGES:
        with patch.object(risk, name, value):
            rows.append(run(label))
    gaps = pos.assign(naic=pos.naic.where(pos.naic != "6", "2.B"))
    rows.append(run("Two unrated holdings treated as 2.B, not NAIC 6", gaps))

    t10 = market.set_index("series").latest["DGS10"]
    old, new = (risk.evaluate(pos, liab, deriv, risk.Scenario("x", old_clo_factors=o), t10) for o in (True, False))
    clo = [dict(entity=e, old=old.rbc_ratio[e], new=new.rbc_ratio[e]) for e in liab.index]
    compare = [dict(naic=n, bond=100 * risk.FACTOR[n], clo=100 * risk.CLO_FACTOR[n]) for n in
               ("1.A", "1.F", "2.B", "3.B", "4.B")]
    funding = {r["name"]: r for r in risk.compare_funding(pos, liab, deriv, market, limits, deal)}
    return dict(funding=funding, line_fee=risk.LINE_FEE, borrow_bp=risk.BORROW_SPREAD_BP, rows=rows, clo=clo, compare=compare, requested=deal["amount_mm"], as_of=f"{risk.AS_OF:%B %d, %Y}",
                sizes=[(e, new.size_factor[e]) for e in liab.index])


if __name__ == "__main__":
    env = Environment(loader=FileSystemLoader(HERE / "templates"), trim_blocks=True, lstrip_blocks=True)
    (HERE / "output" / "validation.md").write_text(env.get_template("validation.md.j2").render(results()))
    print("Wrote output/validation.md")
