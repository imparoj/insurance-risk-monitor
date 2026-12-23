import json
import xml.etree.ElementTree as ET
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

import deal_intake
import risk
from deal_intake import Deal, failed_checks


@pytest.fixture(scope="module")
def book():
    return risk.load()


def one(**kw):
    row = dict(position_id="X", legal_entity="A", asset_class="Public Corporate", issuer="I", sector="S",
               geography="US", currency="USD", naic="2.B", prior_naic="2.B", book_value=100.0, market_value=100.0,
               spread_bp=200, rate_duration=5.0, spread_duration=4.0, convexity=0.0, liquidity_tier=2, ltv=np.nan,
               debt_yield=np.nan, maturity=pd.NaT, is_pik=0)
    return pd.DataFrame([row | kw])


def test_controls_catch_planted_errors_and_treat_them(book):
    pos, *_, exceptions = book
    assert exceptions.control.value_counts().to_dict() == {
        "Duplicate position": 2, "Invalid NAIC designation": 2, "Price outside 40-160% of book": 1,
        "Valuation older than 95 days": 1, "Book value does not tie to ledger": 1}
    assert pos.position_id.is_unique and pos.naic.isin(risk.FACTOR).all()
    assert pos.market_value.between(.4 * pos.book_value, 1.6 * pos.book_value).all()
    assert pos.book_value.sum() == pytest.approx(60_000, abs=1)


def test_rbc_by_hand():
    pos = pd.concat([one(), one(naic="EQUITY", asset_class="Alternatives", rate_duration=0, spread_duration=0)])
    liab = pd.DataFrame(dict(tac=[100.0], c2=[3.0], c3a=[2.477], c4a=[1.0], surrenderable=[0.0]), index=["A"])
    deriv = pd.DataFrame(dict(legal_entity=["A"], instrument=["FX swap"], notional=[0.0], dv01=[0.0]))
    r = risk.evaluate(pos, liab, deriv, risk.BASE, 4.0).loc["A"]
    assert r.required_capital == pytest.approx(1 + (4 ** 2 + 30 ** 2 + 3 ** 2) ** .5)    # C-1o 1.523 + C-3a 2.477
    assert r.rbc_ratio == pytest.approx(100 * 100 / r.required_capital)


def test_price_loss_and_migration_by_hand():
    s = risk.Scenario("s", rate_bp=100, baa_bp=100, migrate={"*": .5})
    r = risk.position_results(one(), s, 4.0).iloc[0]
    assert r.mv_change == pytest.approx(-9)                               # 5yr x 1% + 4yr x 1%
    assert r.c1 == pytest.approx(100 * (.01523 + .02168) / 2)
    r = risk.position_results(one(), risk.Scenario("s", years=1, pd_mult={"*": 10}), 4.0).iloc[0]
    assert r.loss == pytest.approx(100 * .018 * .60)


def test_refinancing_shortfall_by_hand():
    soon, later = risk.AS_OF + pd.DateOffset(months=6), risk.AS_OF + pd.DateOffset(months=60)
    loan = dict(asset_class="Commercial Mortgage", naic="CM2", ltv=.65, debt_yield=.20)
    pos = pd.concat([one(**loan, maturity=soon), one(**loan, maturity=later)])
    s = risk.Scenario("s", cre_value_fall=.30)
    assert risk.refi_loss(pos, s, 4.0).tolist() == pytest.approx([100 * .30 * .5, 0])     # value test binds
    s = risk.Scenario("s", cre_value_fall=0, rate_bp=1000)    # income test binds: 10 / (1.25 x 16%) = 50 supportable
    assert risk.refi_loss(pos.assign(debt_yield=.10), s, 4.0).tolist() == pytest.approx([25, 0])


def test_liquidity_need_counts_only_losing_swaps(book):
    pos, liab, deriv, market, *_ = book
    up = risk.evaluate(pos, liab, deriv, risk.Scenario("u", rate_bp=100), 4.0).liquidity_need
    down = risk.evaluate(pos, liab, deriv, risk.Scenario("d", rate_bp=-100), 4.0).liquidity_need
    assert up["Sample Life"] == pytest.approx(320) and (down == 0).all()


def test_limit_directions():
    limits = pd.DataFrame(dict(metric=["a", "b", "c"], limit=[10, 300, 300], direction=["max", "min", "min"],
                               description=""))
    m = pd.DataFrame(dict(a=[9.5], b=[290.0], c=[-5.0]), index=["A"])
    assert risk.check_limits(m, limits).status.tolist() == ["Warning", "Breach", "Breach"]


def test_deal_is_funded_and_max_size_is_tight(book):
    pos, liab, deriv, market, limits, _ = book
    deal = json.loads((risk.DATA / "deal.json").read_text())["fields"]
    after = risk.add_deal(pos, deal)
    assert after.market_value.sum() == pytest.approx(pos.market_value.sum())
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal)
    assert result["blocking"] and 0 < result["max_size"] < deal["amount_mm"]
    fits = risk.assess_deal(pos, liab, deriv, market, limits, deal | {"amount_mm": result["max_size"]})
    too_big = risk.assess_deal(pos, liab, deriv, market, limits, deal | {"amount_mm": result["max_size"] + 25})
    assert not fits["blocking"] and too_big["blocking"]
    with pytest.raises(ValueError):
        risk.add_deal(pos, deal, 1e6)


def test_deal_that_worsens_an_existing_breach_is_blocked(book):
    pos, liab, deriv, market, limits, _ = book
    deal = json.loads((risk.DATA / "deal.json").read_text())["fields"] | {"legal_entity": "Sample Annuity"}
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal)
    assert result["blocking"] and result["max_size"] == 0


GOOD = {
    "issuer": ("Halyard Data Infrastructure Holdings LLC", "Halyard Data Infrastructure Holdings LLC"),
    "legal_entity": ("Sample Life", "USD 350,000,000 to Sample Life"),
    "asset_class": ("Private Credit", "Senior secured private placement notes"),
    "sector": ("Infrastructure", "Infrastructure (contracted data center campus, US South)"),
    "naic": ("2.C", "expected NAIC designation 2.C"),
    "amount_mm": (350, "Proposed Allocation: USD 350,000,000"),
    "spread_bp": (285, "10-year Treasury plus 285 basis points"),
    "rate_duration": (5.9, "Modified Duration:   5.9 years"),
    "spread_duration": (5.8, "Spread duration 5.8 years"),
}


def draft(**changes):
    return Deal(**{k: dict(value=v, quote=q) for k, (v, q) in (GOOD | changes).items()})


def test_evidence_checks():
    doc = (risk.DATA / "term_sheet.txt").read_text()
    assert failed_checks(draft(), doc) == {}
    bad = failed_checks(draft(amount_mm=(900, GOOD["amount_mm"][1]), spread_bp=(285, "plus 285bp all-in"),
                              naic=("2.A", GOOD["naic"][1])), doc)
    assert set(bad) == {"amount_mm", "spread_bp", "naic"}


def test_ai_deal_needs_approval_and_reapproval_after_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(deal_intake, "DEAL", tmp_path / "deal.json")
    monkeypatch.setattr(deal_intake, "AUDIT", tmp_path / "audit.jsonl")

    def client(deal, stop="end_turn"):
        reply = NS(stop_reason=stop, parsed_output=deal, model="stub")
        return NS(beta=NS(messages=NS(parse=lambda **kw: reply)))
    sheet = risk.DATA / "term_sheet.txt"

    with pytest.raises(RuntimeError):
        deal_intake.extract(sheet, client(None, "refusal"))
    deal_intake.extract(sheet, client(draft()))
    with pytest.raises(PermissionError, match="not been approved"):
        deal_intake.load_deal()
    deal_intake.approve("Reviewer")
    saved = deal_intake.load_deal()
    assert saved["fields"]["amount_mm"] == 350
    saved["fields"]["amount_mm"] = 500
    deal_intake.DEAL.write_text(json.dumps(saved))
    with pytest.raises(PermissionError, match="edited after approval"):
        deal_intake.load_deal()

    deal_intake.extract(sheet, client(draft(naic=("2.B", GOOD["naic"][1]))))
    with pytest.raises(SystemExit):
        deal_intake.approve("Reviewer")
    deal_intake.approve("Reviewer", override="checked by phone")
    events = [json.loads(line)["event"] for line in deal_intake.AUDIT.read_text().splitlines()]
    assert events == ["extracted", "approved", "extracted", "approved"]


def test_report_builds():
    import report
    context = report.build()
    html = (report.HERE / "output" / "dashboard.html").read_text()
    ET.parse(report.HERE / "output" / "hero.svg")
    assert f"**${context['result']['max_size']}mm**" in (report.HERE / "README.md").read_text()    # headline is current
    assert context["breaches"] and "nan" not in html.lower().replace("nance", "").replace("finan", "")
