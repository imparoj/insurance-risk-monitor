import csv
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from math import ceil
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
    pos = pd.concat([one(), one(naic="EQUITY", asset_class="Alternatives"), one(asset_class="Treasury", naic="1.A")])
    liab = pd.DataFrame(dict(tac=[100.0], c2=[3.0], c3a=[2.0], c4a=[.5], surrenderable=[0.0]), index=["A"])
    deriv = pd.DataFrame(dict(legal_entity=["A"], instrument=["FX swap"], notional=[0.0], dv01=[0.0]))
    r = risk.evaluate(pos, liab, deriv, risk.BASE, 4.0).loc["A"]
    bond, equity = 100 * .01523 * 2.4 * (1 - .168), 100 * .30 * (1 - .21)     # one issuer: size factor 2.4
    before = .5 + ((bond + 2) ** 2 + equity ** 2 + 3 ** 2) ** .5              # Treasuries add nothing
    assert r.required_capital == pytest.approx(before + .03 * before - .5)
    assert r.rbc_ratio == pytest.approx(100 * 100 / r.required_capital)


def test_required_capital_matches_a_second_calculation(book):
    """Plain loops with the NAIC form's own steps, sharing only the factor file with the engine."""
    pos, liab, deriv, *_ = book
    table = {row["naic"]: row for row in csv.DictReader(open(risk.DATA / "rbc_factors.csv"))}
    engine = risk.evaluate(pos, liab, deriv, risk.BASE, 5.0).required_capital
    for entity, given in liab.iterrows():
        bonds = clos = loans = equity = 0.0
        issuers = set()
        for p in pos[pos.legal_entity == entity].to_dict("records"):
            f = table[p["naic"]]
            keep = 1 - float(f["tax_rate"])
            if p["asset_class"] == "Treasury":
                continue
            if f["scale"] == "bond":
                issuers.add(p["issuer"])
            if p["asset_class"] == "CLO":
                thin = .1177 if p["naic"][0] in "345" or p["naic"] == "2.C" else 0
                clos += p["book_value"] * (float(f["clo_factor"]) + thin) * keep
            elif f["scale"] == "bond":
                bonds += p["book_value"] * float(f["factor"]) * keep
            elif f["scale"] == "mortgage":
                loans += p["book_value"] * float(f["factor"]) * keep
            else:
                equity += p["book_value"] * float(f["factor"]) * keep
        weights = [2.40] * 50 + [1.53] * 50 + [.85] * 400 + [.82] * 10_000
        size = sum(weights[:len(issuers)]) / len(issuers)
        total = given.c4a + ((bonds * size + clos + loans + given.c3a) ** 2 + equity ** 2 + given.c2 ** 2) ** .5
        assert engine[entity] == pytest.approx(total + max(0, .03 * total - given.c4a))


def test_clo_factors():
    clo = pd.concat([one(asset_class="CLO", naic=n) for n in ("1.A", "2.C", "5.C", "6")])
    after_tax = [.0004 * .832, (.0328 + .1177) * .832, (.8512 + .1177) * .832, .9256 * .79]
    assert risk.position_results(clo, risk.BASE, 4.0).c1.tolist() == pytest.approx([100 * f for f in after_tax])
    old = risk.position_results(clo, risk.Scenario("o", old_clo_factors=True), 4.0).c1
    assert old.iloc[0] == pytest.approx(100 * .00158 * .832)


def test_price_loss_and_migration_by_hand():
    s = risk.Scenario("s", rate_bp=100, baa_bp=100, migrate={"*": .5})
    r = risk.position_results(one(), s, 4.0).iloc[0]
    assert r.mv_change == pytest.approx(-9)                               # 5yr x 1% + 4yr x 1%
    assert r.c1 == pytest.approx(100 * (.01523 + .02168) / 2 * (1 - .168))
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
    assert risk.assess_deal(pos, liab, deriv, market, limits, deal)["max_size"] == 0      # short of cash before the deal
    # a limit just under today's coverage leaves room for part of the deal
    today = risk.measure(pos, liab, deriv, market)[0].stressed_liquidity[deal["legal_entity"]]
    limits = limits.assign(limit=limits.limit.where(limits.metric != "stressed_liquidity", today - .05))
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal)
    assert result["blocking"] and 0 < result["max_size"] < deal["amount_mm"]
    fits = risk.assess_deal(pos, liab, deriv, market, limits, deal | {"amount_mm": result["max_size"]})
    too_big = risk.assess_deal(pos, liab, deriv, market, limits, deal | {"amount_mm": result["max_size"] + 25})
    assert not fits["blocking"] and too_big["blocking"]
    assert fits["cash_short"] == 0 < too_big["cash_short"] < result["cash_short"]
    with pytest.raises(ValueError):
        risk.add_deal(pos, deal, 1e6)


def test_deal_that_worsens_an_existing_breach_is_blocked(book):
    pos, liab, deriv, market, limits, _ = book
    deal = json.loads((risk.DATA / "deal.json").read_text())["fields"] | {"legal_entity": "Sample Annuity"}
    result = risk.assess_deal(pos, liab, deriv, market, limits, deal)
    assert result["blocking"] and result["max_size"] == 0


def test_combined_crisis_has_the_full_recession_and_the_full_cash_call(book):
    pos, liab, deriv, market, *_ = book
    _, stress = risk.measure(pos, liab, deriv, market)
    both, recession, run = (stress.loc[n] for n in ("Combined crisis", "Credit recession", "Liquidity stress"))
    assert both.rbc_ratio.to_dict() == pytest.approx(recession.rbc_ratio.to_dict())      # same losses and downgrades
    assert both.liquidity_need.to_dict() == pytest.approx(run.liquidity_need.to_dict())  # same surrenders and margin
    assert (both.liquid_sources < run.liquid_sources).all()
    like_2008 = stress.loc["2008-style crisis"]      # the recession itself, with surrenders of 30% and no margin calls
    assert like_2008.rbc_ratio.to_dict() == pytest.approx(recession.rbc_ratio.to_dict())
    assert like_2008.liquid_sources.to_dict() == pytest.approx(recession.liquid_sources.to_dict())
    assert like_2008.liquidity_need.to_dict() == pytest.approx((.30 * liab.surrenderable).to_dict())


def test_the_stated_cash_makes_the_deal_fit(book):
    pos, liab, deriv, market, limits, _ = book
    deal = json.loads((risk.DATA / "deal.json").read_text())["fields"]
    short = risk.assess_deal(pos, liab, deriv, market, limits, deal)["cash_short"]
    enough, less = (risk.assess_deal(pos, liab.assign(credit_line=x), deriv, market, limits, deal)
                    for x in (short + .01, short - 1))
    assert not enough["blocking"] and enough["max_size"] >= deal["amount_mm"] and less["blocking"]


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
    assert f"**${ceil(context['result']['cash_short'])}mm**" in (report.HERE / "README.md").read_text()    # headline is current
    readme = (report.HERE / "README.md").read_text()
    by = {f["name"]: f for f in context["funding"]}
    assert f"${ceil(by['Borrow for the deal\'s term']['line'])}mm line" in readme
    assert f"lose ${-by['Sell Treasuries, no credit line']['gain']:.1f}mm a year" in readme
    assert context["breaches"] and "nan" not in html.lower().replace("nance", "").replace("finan", "")


def test_sensitivities_restore_the_model():
    import validation
    rows = validation.results()["rows"]
    by = {row["label"]: row for row in rows}
    base = rows[0]
    assert by["Default rates doubled"]["stressed"] < base["stressed"]
    assert by["Half of today's 30-day sale capacity"]["liquidity"] < base["liquidity"]
    assert by["Combined crisis scenario left out"]["liquidity"] > base["liquidity"]
    assert by["No market freeze when spreads widen"]["cash"] < base["cash"] < by["Market freeze twice as strong"]["cash"]
    assert by["No portfolio size factor"]["rbc"] > base["rbc"]
    assert risk.PD["1.A"] == .0001 and risk.THIN_CLO_SURCHARGE == .1177


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_browser_sizer_matches_the_engine(book):
    """The website's JavaScript must give the same answer as risk.py for varied deals."""
    from sizer import CLASSES, sizer_data
    pos, liab, deriv, market, limits, _ = book
    rng = np.random.default_rng(1)
    deals = [dict(issuer="New", sector="S", legal_entity=liab.index[i % 3], asset_class=CLASSES[i % 6],
                  naic=str(rng.choice(risk.BOND)), amount_mm=int(rng.integers(1, 24)) * 25,
                  spread_bp=int(rng.integers(50, 600)), rate_duration=round(rng.uniform(0, 14), 1),
                  spread_duration=round(rng.uniform(0, 14), 1), credit_line=i % 4 * 200) for i in range(18)]
    script = (risk.DATA.parent / "templates" / "sizer.js").read_text() + (
        f"const D={json.dumps(sizer_data(pos, liab, deriv, market, limits))};"
        f"console.log(JSON.stringify({json.dumps(deals)}.map(d => assessDeal(D, d, 2 * d.amount_mm))))")
    browser = json.loads(subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout)
    for deal, js in zip(deals, browser):
        line = liab.assign(credit_line=deal["credit_line"])
        py = risk.assess_deal(pos, line, deriv, market, limits, deal)
        for side in ("before", "after"):
            got = {row["metric"]: row for row in js[side]}
            for metric, row in py["table"].iterrows():
                assert got[metric]["value"] == pytest.approx(row[f"value_{side}"]), (deal, side, metric)
                assert got[metric]["status"] == row[f"status_{side}"], (deal, side, metric)
        assert js["maxSize"] == py["max_size"], deal
        assert js["cashShort"] == pytest.approx(py["cash_short"]), deal
        assert sorted(b["description"] for b in js["blocking"]) == sorted(py["blocking"])
        assert js["spreadOnCapital"] == pytest.approx(py["spread_on_capital_pct"])


def test_deeper_downgrades_by_hand():
    s = risk.Scenario("s", migrate={"*": .5}, notches=2.5)                      # from 2.B: half to 3.A, half to 3.B
    fallen = (risk.FACTOR["3.A"] + risk.FACTOR["3.B"]) / 2
    after_tax = (.5 * risk.FACTOR["2.B"] + .5 * fallen) * (1 - .168)
    assert risk.position_results(one(), s, 4.0).c1.tolist() == pytest.approx([100 * after_tax])
    assert risk.scale_shocks(s, .5, 4.0).notches == pytest.approx(1.25)
    assert risk.scale_shocks(risk.Scenario("s"), .5, 4.0).notches == 1          # never less than one notch


def test_downgraded_holdings_are_harder_to_sell(book):
    _, _, deriv, *_ = book
    liab = pd.DataFrame(dict(tac=[100.0], c2=[3.0], c3a=[2.0], c4a=[.5], surrenderable=[100.0]), index=["A"])
    hedges = deriv.iloc[:0]
    pos = one(liquidity_tier=2)
    calm = risk.evaluate(pos, liab, hedges, risk.Scenario("s", lapse=.1), 4.0).liquid_sources["A"]
    hit = risk.evaluate(pos, liab, hedges, risk.Scenario("s", lapse=.1, migrate={"*": .5}, notches=2), 4.0)
    assert calm == pytest.approx(100 * .25 * .96)
    assert hit.liquid_sources["A"] == pytest.approx(calm * (.5 + .5 * .75 ** 2))      # half fall two notches


def test_markets_freeze_as_spreads_widen():
    pos = pd.concat([one(), one(asset_class="Treasury", naic="1.A"), one(asset_class="CLO")])
    share = risk.position_results(pos, risk.Scenario("s", baa_bp=200, migrate={"CLO": 1}), 4.0).saleable
    assert share.tolist() == pytest.approx([.78, 1, .78 * .75])                         # Treasuries still trade
    assert risk.position_results(pos, risk.Scenario("s", baa_bp=1000), 4.0).saleable.tolist() == [0, 1, 0]


def test_first_crossing():
    coverage = pd.Series({0.0: np.nan, .25: 4.0, .5: 2.0, .75: 4 / 3, 1.0: 1.0})     # coverage = 1 / shock size
    assert risk._first_crossing(coverage, 1.5) == pytest.approx(2 / 3)
    assert risk._first_crossing(coverage, .5) == np.inf
    assert risk._first_crossing(pd.Series({0.0: 90.0, .25: 80.0}), 100) == 0


def test_reverse_stress_finds_the_breaking_point(book):
    pos, liab, deriv, market, limits, _ = book
    t10 = market.set_index("series").latest["DGS10"]
    named = {s.name: s for s in risk.scenarios(market)}
    normal = risk.measure(pos, liab, deriv, market)[1]
    for name, s in named.items():
        same = risk.evaluate(pos, liab, deriv, risk.scale_shocks(s, 1, t10), t10)
        assert same.rbc_ratio.to_dict() == pytest.approx(normal.loc[name].rbc_ratio.to_dict())
    table = risk.reverse_stress(pos, liab, deriv, market, limits)
    assert len(table) == len(named) * len(liab) and (table.limit_at <= table.failure_at).all()
    failing = table[table.failure_at < np.inf]
    assert len(failing)
    for r in failing.itertuples():
        at = risk.evaluate(pos, liab, deriv, risk.scale_shocks(named[r.scenario], r.failure_at, t10), t10)
        assert at.loc[r.legal_entity, r.failure_metric] == pytest.approx(risk.FAILURE[r.failure_metric], rel=.01)


def test_local_app_reruns_the_engine(book):
    """The What if presets must equal the dashboard's scenarios, bad input is refused, and private files are not served."""
    import http.client
    import threading
    from app import make_server, presets
    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, path, body=None, host="localhost"):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port)
        c.request(method, path, body if body is None else json.dumps(body), {"Host": host})
        reply = c.getresponse()
        return reply.status, reply.read()

    try:
        pos, liab, deriv, market, limits, _ = book
        stress = risk.measure(pos, liab, deriv, market)[1]
        for name, shocks in presets(market).items():
            status, body = call("POST", "/api/what-if", shocks | {"credit_line": 0, "with_deal": False})
            assert status == 200, body
            for entity, got in json.loads(body).items():
                want = stress.loc[name, entity]
                assert [got["rbc"], got["coverage"], got["loss"]] == pytest.approx(
                    [want.rbc_ratio, want.liquidity_coverage, want.loss], abs=1e-3), (name, entity)
        ask = shocks | {"credit_line": 500, "with_deal": True}
        more, less = (json.loads(call("POST", "/api/what-if", ask | {"credit_line": x})[1])["Sample Life"] for x in (500, 0))
        assert more["sources"] - less["sources"] == pytest.approx(500)
        for bad in (ask | {"lapse": 2}, ask | {"lapse": "0.1"}, ask | {"lapse": float("nan")}, {"lapse": .1}, [], ask | {"with_deal": 1}):
            assert call("POST", "/api/what-if", bad)[0] == 400, bad
        page = call("GET", "/output/dashboard.html")[1]
        assert b'id="what-if-form"' in page and b'id="what-if-form"' not in (risk.DATA.parent / "output" / "dashboard.html").read_bytes()
        assert call("GET", "/index.html")[0] == call("GET", "/output/sizer.html")[0] == 200
        assert {call("GET", p)[0] for p in ("/data/positions.csv", "/output/../data/deal.json", "/.git/config", "/output/%2e%2e/risk.py")} == {404}
        assert call("GET", "/", host="evil.example")[0] == 403
    finally:
        server.shutdown()
        server.server_close()


def test_cash_calls_add_up(book):
    pos, liab, deriv, market, *_ = book
    stress = risk.measure(pos, liab, deriv, market)[1]
    assert (stress.withdrawals + stress.swap_margin + stress.fx_margin).to_numpy() == pytest.approx(stress.liquidity_need.to_numpy())


def test_funding_comparison(book):
    """Every option must just meet the cash limit, and the yearly gain must match arithmetic done here."""
    pos, liab, deriv, market, limits, _ = book
    deal = json.loads((risk.DATA / "deal.json").read_text())["fields"]
    e, floor = deal["legal_entity"], limits.set_index("metric").limit["stressed_liquidity"]
    by = {r["name"]: r for r in risk.compare_funding(pos, liab, deriv, market, limits, deal)}
    assert len(by) == 5
    first = by["Sell Treasuries"]
    assert first["line"] == pytest.approx(risk.assess_deal(pos, liab, deriv, market, limits, deal)["cash_short"])
    assert first["gain"] == pytest.approx(350 * (.0285 - .0030 * .45) - first["line"] * risk.LINE_FEE) and not first["blocking"]
    # borrowing sells nothing, so the gap is the one that exists without the deal
    today = risk.measure(pos, liab, deriv, market)[1].xs(e, level="legal_entity")
    borrow = by["Borrow for the deal's term"]
    assert borrow["line"] == pytest.approx((floor * today.liquidity_need - today.liquid_sources).max())
    assert borrow["given_up"] == pytest.approx(350 * risk.BORROW_SPREAD_BP / 1e4)
    # the swap must land exactly on the limit with no line
    swap = by["Sell Treasuries, no credit line"]
    after = risk.sell(risk.add_deal(pos, deal), e, "Private Credit", swap["swapped"])
    after = risk.sell(after, e, "Treasury", -swap["swapped"])
    assert risk.measure(after, liab, deriv, market)[0].stressed_liquidity[e] == pytest.approx(floor)
    assert after.market_value.sum() == pytest.approx(pos.market_value.sum())
    # an option is dropped, not crashed on, when there is too little to sell
    few = pos[(pos.asset_class != "Public Corporate") | (pos.legal_entity != e)]
    assert "Sell public corporate bonds" not in {r["name"] for r in risk.compare_funding(few, liab, deriv, market, limits, deal)}
