"""Data for the browser deal sizer. Everything is computed by risk.py; templates/sizer.js only adds one deal to it."""
import numpy as np
import pandas as pd

import risk

CLASSES = ["Public Corporate", "Private Credit", "CLO", "Consumer ABS", "RMBS", "CMBS"]


def sizer_data(pos, liab, deriv, market, limits):
    t10 = market.set_index("series").latest["DGS10"]
    scenarios = [risk.BASE, *risk.scenarios(market)]
    treasury = pos.asset_class == "Treasury"
    clo, scale = pos.asset_class == "CLO", pos.naic.map(risk.RBC.scale)
    issuers = pos[~treasury].groupby(["legal_entity", "issuer"]).book_value.sum()
    swaps = deriv.groupby("legal_entity").dv01.sum()

    def total(values, mask, entity):
        return float(values[mask & (pos.legal_entity == entity)].sum())

    everything = pd.Series(True, index=pos.index)
    masks = {"big_pct": pos.naic.str[0].isin(list("3456")), "cre_pct": pos.asset_class.isin(risk.CRE),
             "illiquid_pct": pos.liquidity_tier == 4, "residual_alt_pct": pos.naic.isin(["EQUITY", "RESIDUAL"])}
    entities = {e: dict(
        book=total(pos.book_value, everything, e), market=total(pos.market_value, everything, e),
        treasury_book=total(pos.book_value, treasury, e), treasury_market=total(pos.market_value, treasury, e),
        years=total(pos.market_value * pos.rate_duration, everything, e) + 1e4 * swaps.get(e, 0)
        - liab.reserves[e] * liab.liability_duration[e],
        treasury_years=total(pos.market_value * pos.rate_duration, treasury, e),
        shares={k: total(pos.book_value, m, e) for k, m in masks.items()},
        top_issuer=float(issuers[e].max()),
        issuers=int(pos[(pos.legal_entity == e) & (scale == "bond") & ~treasury].issuer.nunique()),
        tac=float(liab.tac[e]), c2=float(liab.c2[e]), c3a=float(liab.c3a[e]), c4a=float(liab.c4a[e]), stress=[],
    ) for e in liab.index}

    # One dollar of every asset class and rating, so the browser never recomputes losses or capital factors.
    unit = pd.DataFrame([dict(asset_class=c, naic=n) for c in CLASSES for n in risk.BOND]).assign(
        book_value=1.0, market_value=1.0, rate_duration=0.0, spread_duration=.01, convexity=0.0,
        spread_bp=0.0, ltv=np.nan, debt_yield=np.nan, maturity=pd.NaT)
    shocks = []
    for s in scenarios:
        r, whole = risk.position_results(pos, s, t10), risk.evaluate(pos, liab, deriv, s, t10)
        tier = pos.liquidity_tier
        cash = (pos.market_value + r.mv_change) * r.saleable * \
            tier.map(risk.SELLABLE_30D) * (1 - tier.map(risk.SALE_HAIRCUT))
        for e, out in entities.items():
            out["stress"].append(dict(
                bonds=total(r.c1, (scale == "bond") & ~clo & ~treasury, e),
                other=total(r.c1, clo | (scale == "mortgage"), e), equity=total(r.c1, scale == "equity", e),
                loss=float(whole.loss[e]), cash=float(whole.liquid_sources[e]), treasury_cash=total(cash, treasury, e),
                need=float(whole.liquidity_need[e])))
        u = risk.position_results(unit, s, t10)
        shocks.append(dict(name=s.name, rate=s.rate_bp / 1e4, loss=u.loss.tolist(), c1=u.c1.tolist(),
                           saleable=u.saleable.tolist(),
                           spread=(-100 * (u.mv_change + u.loss)).round(12).tolist()))

    tiers = pos.groupby("asset_class").liquidity_tier.agg(lambda t: t.mode()[0])
    return dict(
        entities=entities, shocks=shocks, classes=CLASSES, naics=risk.BOND, limits=limits.to_dict("records"),
        tiers={c: int(tiers[c]) for c in CLASSES}, cre=risk.CRE,
        expected_loss_bp=(1e4 * unit.naic.map(risk.PD) * unit.asset_class.map(risk.LGD)).tolist(),
        cash_share={t: risk.SELLABLE_30D[t] * (1 - risk.SALE_HAIRCUT[t]) for t in risk.SELLABLE_30D},
        size_bands=[[float(min(n, 1e9)), w] for n, w in risk.SIZE_BANDS], operational_risk=risk.OPERATIONAL_RISK)
