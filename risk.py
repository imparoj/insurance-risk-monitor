"""Risk engine: load and control data, then measure capital, liquidity, ALM, stress, limits and new deals.

Units: $mm, basis points, years. Duration-based P&L; statutory capital sees credit loss and migration,
not mark-to-market on bonds, because a life insurer carries them at amortised cost.
"""
import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).parent / "data"
AS_OF = pd.Timestamp("2026-11-30")

# Official NAIC life RBC factors, pre-tax, with the source of each in the file. CLO factors apply from year-end 2026.
RBC = pd.read_csv(DATA / "rbc_factors.csv", index_col="naic", dtype={"naic": str})
BOND, CM = (list(RBC.index[RBC.scale == scale]) for scale in ("bond", "mortgage"))
FACTOR, CLO_FACTOR = RBC.factor.to_dict(), RBC.clo_factor.dropna().to_dict()
THIN_CLO_SURCHARGE = .1177          # tranches 4% thick or less; assumed thin, as thickness is not in the data
THIN_CLO_CATEGORIES = BOND[BOND.index("2.C"):BOND.index("6")]
SIZE_BANDS = [(50, 2.40), (50, 1.53), (100, .85), (300, .85), (np.inf, .82)]     # LR002 line 25, by number of issuers
OPERATIONAL_RISK = .03

# ASSUMPTIONS below are illustrative judgements, not vendor or company data.
PD = dict(zip(BOND, [.0001, .0002, .0003, .0004, .0005, .0006, .0008, .0012, .0018, .0030, .0060, .0100, .0170,
                     .0280, .0420, .0700, .1200, .1900, .2700, 1.0]))
PD |= dict(zip(CM, [.002, .004, .010, .025, .060])) | {"EQUITY": 0.0, "RESIDUAL": .06}
LGD = {"Treasury": 0, "Public Corporate": .60, "Private Credit": .45, "CLO": .35, "Consumer ABS": .45, "RMBS": .30,
       "CMBS": .40, "Commercial Mortgage": .35, "CLO/ABS Residual": .90, "Alternatives": 0}
CRE = ["Commercial Mortgage", "CMBS"]
SELLABLE_30D = {1: 1.0, 2: .25, 3: .08, 4: 0.0}       # share of market value that can be sold in 30 days
SALE_HAIRCUT = {1: .01, 2: .04, 3: .10, 4: 1.0}
DOWNGRADE_SALE_CUT = .25                               # sale capacity lost for each notch a holding falls
# And for each 100bp the Baa spread widens (Treasuries still trade): investment-grade trading in Q3 2008, the worst
# quarter found, fell 16.3% on a year earlier while the spread widened 145bp. Sources are in the validation note.
FREEZE_PER_100BP = .11
LINE_FEE = .0045                                       # a year, on an undrawn credit line; judgement, see the validation note
BORROW_SPREAD_BP = 40                                  # term borrowing over Treasuries, e.g. a Federal Home Loan Bank
SELLING_COST = {"Treasury": 0, "Public Corporate": .003, "Private Credit": .06}      # one-off, in today's market
REFI_DSCR, REFI_LTV, REFI_DEFAULT = 1.25, .65, .50     # new-loan tests; share of shortfall ultimately lost


@dataclass(frozen=True)
class Scenario:
    name: str
    rationale: str = ""
    rate_bp: float = 0
    baa_bp: float = 0                                  # widening at NAIC 2; scaled by quality elsewhere
    years: float = 0                                   # credit-loss horizon
    pd_mult: dict = field(default_factory=dict)        # by asset class; "*" is the default
    migrate: dict = field(default_factory=dict)        # share of each class downgraded
    notches: float = 1                                 # how far they fall; 2.5 means half fall 2 and half fall 3
    equity_fall: float = 0
    cre_value_fall: float | None = None                # not None: re-test loans maturing within 24 months
    lapse: float = 0                                   # share of surrenderable liabilities leaving in 30 days
    usd_fall: float = 0                                # FX hedges lose, so cash collateral is posted
    residual_factor: float = FACTOR["RESIDUAL"]
    clo_factor_mult: float = 1
    old_clo_factors: bool = False                      # charge CLOs as ordinary bonds, as before year-end 2026


BASE = Scenario("Today")


def scenarios(market):
    """Shock sizes come from FRED history (post-2000 peak vs latest) wherever a series exists."""
    m = market.set_index("series")
    baa = 100 * (m.peak - m.latest)["BAA10Y"]
    ratio = m.peak / m.latest
    card, cre, biz = ratio["DRCCLACBS"], ratio["DRCRELEXFACBS"], ratio["DRBLACBS"]
    recession = dict(years=2, pd_mult={"*": biz, "Consumer ABS": card, "RMBS": card} | dict.fromkeys(CRE, cre),
                     migrate={"*": .25, "Treasury": 0}, equity_fall=.35)
    return [
        Scenario("Credit recession", f"Baa spread returns to 2008 peak (+{baa:.0f}bp); business defaults x{biz:.1f}",
                 rate_bp=-150, baa_bp=baa, lapse=.05, **recession),
        Scenario("Higher for longer", "Rates +150bp; floating-rate borrowers strain; surrenders rise",
                 rate_bp=150, baa_bp=50, years=2, pd_mult={"*": 1.3, "Private Credit": 2.5, "CLO": 2.0},
                 migrate={"Private Credit": .30, "Commercial Mortgage": .15}, equity_fall=.10,
                 cre_value_fall=.10, lapse=.15),
        Scenario("CRE refinancing", f"CRE delinquency returns to 2010 peak (x{cre:.1f}); values -30%",
                 rate_bp=50, baa_bp=75, years=2, pd_mult={"*": 1.0} | dict.fromkeys(CRE, cre),
                 migrate=dict.fromkeys(CRE, .40), cre_value_fall=.30, lapse=.03),
        Scenario("Consumer deterioration", f"Card delinquency returns to 2009 peak (x{card:.1f}), doubled for ABS",
                 baa_bp=100, years=2, pd_mult={"*": 1.2, "Consumer ABS": 2 * card, "RMBS": card,
                                             "CLO/ABS Residual": card},
                 migrate={"Consumer ABS": .40, "RMBS": .15}, equity_fall=.10, lapse=.03),
        Scenario("Liquidity stress", "Mass surrender with rates +200bp and spreads +150bp",
                 rate_bp=200, baa_bp=150, lapse=.30, usd_fall=.05),
        Scenario("Combined crisis", "The liquidity stress plus the credit recession's defaults, downgrades and stock losses",
                 rate_bp=200, baa_bp=150, lapse=.30, usd_fall=.05, **recession),
        Scenario("2008-style crisis", f"The credit recession (rates -150bp, Baa spread +{baa:.0f}bp) plus mass surrender",
                 rate_bp=-150, baa_bp=baa, lapse=.30, **recession),      # the dollar rose in 2008, so no FX margin call
        Scenario("FX collateral", "US dollar -20%: FX hedges lose and collateral is called in cash",
                 rate_bp=50, usd_fall=.20, lapse=.03),
        Scenario("Capital rule change", "Hypothetical: residual charge 45% to 60%, new CLO factors raised by half",
                 residual_factor=.60, clo_factor_mult=1.5),
    ]


def custom_scenario(market, lapse, rate_bp, baa_bp, equity_fall, usd_fall, credit):
    """A what-if scenario. `credit` scales the credit recession's defaults and downgrades: 0 is none, 1 is that scenario."""
    recession = next(s for s in scenarios(market) if s.name == "Credit recession")
    scaled = scale_shocks(recession, credit, market.set_index("series").latest["DGS10"])
    return replace(scaled, name="What if", rationale="", years=recession.years * min(1, credit), lapse=lapse,
                   rate_bp=rate_bp, baa_bp=baa_bp, equity_fall=equity_fall, usd_fall=usd_fall)


def load():
    """Return (positions, liabilities, derivatives, market, limits, exceptions) after SQL controls."""
    csv = {n: pd.read_csv(DATA / f"{n}.csv") for n in
           ("positions", "ledger", "liabilities", "derivatives", "market", "limits")}
    db = sqlite3.connect(":memory:")
    csv["positions"].to_sql("positions", db, index=False)
    csv["ledger"].to_sql("ledger", db, index=False)
    pd.DataFrame({"naic": list(FACTOR)}).to_sql("factors", db, index=False)
    db.executescript((Path(__file__).parent / "controls.sql").read_text().format(as_of=AS_OF.date()))
    exceptions = pd.read_sql("SELECT * FROM exceptions", db)
    pos = pd.read_sql("SELECT * FROM clean_positions", db, parse_dates=["maturity"])
    db.close()
    return (pos, csv["liabilities"].set_index("legal_entity"), csv["derivatives"], csv["market"],
            csv["limits"], exceptions)


def _by_class(pos, mapping, default):
    return pos.asset_class.map(lambda c: mapping.get(c, mapping.get("*", default)))


def _notch_down(naic, notches=1):
    for scale in (BOND, CM):
        if naic in scale:
            return scale[min(scale.index(naic) + notches, len(scale) - 1)]
    return naic


def refi_loss(pos, s, treasury_10y):
    """Loss on mortgages maturing within 24 months if the replacement loan cannot cover the balance."""
    due = (pos.asset_class == "Commercial Mortgage") & (pos.maturity <= AS_OF + pd.DateOffset(months=24))
    rate = (treasury_10y + s.rate_bp / 100) / 100 + pos.spread_bp / 1e4
    by_income = pos.debt_yield * pos.book_value / (REFI_DSCR * rate)
    by_value = REFI_LTV * (pos.book_value / pos.ltv) * (1 - s.cre_value_fall)
    shortfall = (pos.book_value - np.minimum(by_income, by_value)).clip(lower=0)
    return (shortfall * REFI_DEFAULT).where(due, 0.0)


def position_results(pos, s, treasury_10y):
    """Per-position expected loss, market value change and C-1 charge under a scenario."""
    pd_ = (pos.naic.map(PD) * _by_class(pos, s.pd_mult, 1.0)).clip(upper=1)
    loss = pos.book_value * (1 - (1 - pd_) ** s.years) * pos.asset_class.map(LGD)
    if s.cre_value_fall is not None:
        loss = np.maximum(loss, refi_loss(pos, s, treasury_10y))
    equity = pos.naic == "EQUITY"
    loss = loss.where(~equity, pos.book_value * s.equity_fall)

    beta = pos.naic.str[0].map({"1": .6, "2": 1.0, "3": 2.0, "4": 3.0, "5": 4.0, "6": 4.0, "C": 1.2}).fillna(0)
    dy, ds = s.rate_bp / 1e4, s.baa_bp * beta / 1e4
    pct = -pos.rate_duration * dy + .5 * pos.convexity * dy ** 2 - pos.spread_duration * ds
    mv_change = np.maximum(pos.market_value * pct - loss, -pos.market_value)

    share = _by_class(pos, s.migrate, 0.0)
    whole, part = divmod(s.notches, 1)

    def fallen(notches):
        return _c1_factor(pos.naic.map(lambda n: _notch_down(n, int(notches))), pos.asset_class, s)

    factor = (1 - share) * fallen(0) + share * ((1 - part) * fallen(whole) + part * fallen(whole + 1))
    return pd.DataFrame({"loss": loss, "mv_change": mv_change, "c1": (pos.book_value - loss) * factor,
                         "saleable": (1 - share + share * (1 - DOWNGRADE_SALE_CUT) ** s.notches)
                         * np.where(pos.asset_class == "Treasury", 1, max(0, 1 - FREEZE_PER_100BP * s.baa_bp / 100))})


def _c1_factor(naic, asset_class, s):
    """After-tax C-1 factor. US Treasuries are exempt."""
    factor = naic.map(FACTOR | {"RESIDUAL": s.residual_factor})
    if not s.old_clo_factors:
        clo = naic.map(CLO_FACTOR) + naic.isin(THIN_CLO_CATEGORIES) * THIN_CLO_SURCHARGE
        factor = factor.where(asset_class != "CLO", clo * s.clo_factor_mult)
    return factor.where(asset_class != "Treasury", 0.0) * (1 - naic.map(RBC.tax_rate))


def size_factor(issuers):
    """LR002 portfolio size factor: a bond book with fewer issuers needs more capital per dollar."""
    weighted, left = 0.0, issuers
    for band, weight in SIZE_BANDS:
        weighted += min(left, band) * weight
        left -= min(left, band)
    return weighted / issuers


def evaluate(pos, liab, deriv, s, treasury_10y):
    """One row per legal entity: loss, capital, RBC ratio and 30-day liquidity coverage."""
    r = position_results(pos, s, treasury_10y)
    ent = pos.legal_entity
    scale, clo = pos.naic.map(RBC.scale), pos.asset_class == "CLO"

    def c1(mask):
        return r.c1.where(mask, 0).groupby(ent).sum()

    # CLO issuers count towards the size factor in 2026 filings, but it is applied only to other bonds.
    rated = (scale == "bond") & (pos.asset_class != "Treasury")
    size = pos[rated].groupby("legal_entity").issuer.nunique().map(size_factor)
    c1o = c1(rated & ~clo).mul(size, fill_value=1) + c1(clo) + c1(scale == "mortgage")
    c1cs = c1(scale == "equity")
    loss = r.loss.groupby(ent).sum()
    # LR031 line 67: C-1o moves with C-3a; C-1cs and C-2 are independent; C-4a is added outside. Then line 70.
    required = liab.c4a + np.sqrt((c1o + liab.c3a) ** 2 + c1cs ** 2 + liab.c2 ** 2)
    required += (OPERATIONAL_RISK * required - liab.c4a).clip(lower=0)
    tac = liab.tac - loss

    tier = pos.liquidity_tier
    cash = (pos.market_value + r.mv_change) * tier.map(SELLABLE_30D) * r.saleable * (1 - tier.map(SALE_HAIRCUT))
    fx = deriv[deriv.instrument == "FX swap"].groupby("legal_entity").notional.sum()
    fx_margin = (fx * s.usd_fall).reindex(liab.index, fill_value=0)
    swap_margin = (deriv.groupby("legal_entity").dv01.sum() * s.rate_bp).reindex(liab.index, fill_value=0).clip(lower=0)
    withdrawals = liab.surrenderable * s.lapse
    need = withdrawals + swap_margin + fx_margin
    sources = cash.groupby(ent).sum() + liab.get("credit_line", 0)      # optional: committed, undrawn credit
    return pd.DataFrame({"loss": loss, "mv_change": r.mv_change.groupby(ent).sum(), "c1": c1o + c1cs,
                         "size_factor": size, "tac": tac, "required_capital": required, "rbc_ratio": 100 * tac / required,
                         "liquid_sources": sources, "liquidity_need": need, "withdrawals": withdrawals,
                         "swap_margin": swap_margin, "fx_margin": fx_margin,
                         "liquidity_coverage": sources / need.where(need > 0)}).rename_axis("legal_entity")


def duration_gap(pos, liab, deriv):
    """Years by which assets (with swaps) are longer than liabilities, scaled by asset market value."""
    asset_dv01 = (pos.market_value * pos.rate_duration).groupby(pos.legal_entity).sum() / 1e4
    dv01 = asset_dv01 + deriv.groupby("legal_entity").dv01.sum() - liab.reserves * liab.liability_duration / 1e4
    return dv01 * 1e4 / pos.groupby("legal_entity").market_value.sum()


def measure(pos, liab, deriv, market):
    """Return (metrics by entity, stress results by scenario and entity)."""
    t10 = market.set_index("series").latest["DGS10"]
    stress = pd.concat({s.name: evaluate(pos, liab, deriv, s, t10) for s in [BASE, *scenarios(market)]},
                       names=["scenario"])
    total = pos.groupby("legal_entity").book_value.sum()

    def pct(mask):
        return 100 * pos[mask].groupby("legal_entity").book_value.sum().reindex(total.index, fill_value=0) / total

    issuers = pos[pos.asset_class != "Treasury"].groupby(["legal_entity", "issuer"]).book_value.sum()
    shocked = stress.drop(index="Today", level="scenario").groupby("legal_entity")
    return pd.DataFrame({
        "big_pct": pct(pos.naic.str[0].isin(list("3456"))),
        "cre_pct": pct(pos.asset_class.isin(CRE)),
        "illiquid_pct": pct(pos.liquidity_tier == 4),
        "residual_alt_pct": pct(pos.naic.isin(["EQUITY", "RESIDUAL"])),
        "top_issuer_pct": 100 * issuers.groupby("legal_entity").max() / total,
        "duration_gap": duration_gap(pos, liab, deriv),
        "rbc_ratio": stress.loc["Today"].rbc_ratio,
        "stressed_rbc_ratio": shocked.rbc_ratio.min(),
        "stressed_liquidity": shocked.liquidity_coverage.min(),
    }), stress


def scale_shocks(s, k, treasury_10y):
    """The same scenario with every shock k times as large. The loss horizon stays fixed; rates stop at zero.

    Above 1, more holdings are downgraded and each falls further: k times as many, by k notches."""
    return replace(
        s, rate_bp=max(k * s.rate_bp, -100 * treasury_10y), baa_bp=k * s.baa_bp,
        pd_mult={c: max(0, 1 + k * (m - 1)) for c, m in s.pd_mult.items()},
        migrate={c: min(1, k * share) for c, share in s.migrate.items()}, notches=max(1, k * s.notches),
        equity_fall=min(1, k * s.equity_fall), lapse=min(1, k * s.lapse), usd_fall=min(1, k * s.usd_fall),
        cre_value_fall=None if s.cre_value_fall is None else min(1, k * s.cre_value_fall),
        residual_factor=min(1, FACTOR["RESIDUAL"] + k * (s.residual_factor - FACTOR["RESIDUAL"])),
        clo_factor_mult=1 + k * (s.clo_factor_mult - 1))


FAILURE = {"rbc_ratio": 100, "liquidity_coverage": 1.0}      # company action level; cash no longer covers outflows
MAX_SCALE, SCALE_STEP = 5, .125


def _first_crossing(value, floor):
    """Shock size at which value first falls to floor. Share of floor used is near linear, so interpolate it."""
    used = np.where(value.isna(), 0, np.where(value > 0, floor / value.where(value > 0), 1e9))
    if not (used >= 1).any():
        return np.inf
    i = int(np.argmax(used >= 1))
    if i == 0:
        return 0.0
    low, high = value.index[i - 1], value.index[i]
    return float(low + (high - low) * (1 - used[i - 1]) / (used[i] - used[i - 1]))


def reverse_stress(pos, liab, deriv, market, limits):
    """How many times each scenario's shocks must grow before a limit breaks, and before the insurer fails.

    Infinity means it holds up to MAX_SCALE."""
    t10 = market.set_index("series").latest["DGS10"]
    limit = limits.set_index("metric").limit
    own = {"rbc_ratio": limit["stressed_rbc_ratio"], "liquidity_coverage": limit["stressed_liquidity"]}
    rows = []
    for s in scenarios(market):
        path = pd.concat({k: evaluate(pos, liab, deriv, scale_shocks(s, k, t10), t10)
                          for k in np.arange(0, MAX_SCALE + SCALE_STEP, SCALE_STEP)})
        for entity in liab.index:
            at = path.xs(entity, level=1)
            breaks = {m: _first_crossing(at[m], floor) for m, floor in own.items()}
            fails = {m: _first_crossing(at[m], floor) for m, floor in FAILURE.items()}
            k = min(fails.values())
            rows.append(dict(scenario=s.name, legal_entity=entity, limit_at=min(breaks.values()), failure_at=k,
                             limit_metric=min(breaks, key=breaks.get), failure_metric=min(fails, key=fails.get),
                             shocks=describe_shocks(scale_shocks(s, k, t10)) if k < np.inf else ""))
    return pd.DataFrame(rows).sort_values(["failure_at", "limit_at"], ignore_index=True)


def describe_shocks(s):
    worst = max(s.pd_mult.values(), default=1)
    parts = [(s.lapse, f"{s.lapse:.1%} surrender"), (s.usd_fall, f"dollar -{s.usd_fall:.0%}"),
             (s.rate_bp, f"rates {s.rate_bp:+.0f}bp"), (s.baa_bp, f"Baa spread +{s.baa_bp:.0f}bp"),
             (worst > 1, f"defaults up to x{worst:.1f}"), (s.equity_fall, f"equity -{s.equity_fall:.0%}"),
             (s.migrate, f"downgrades of {s.notches:.1f} notches"),
             (s.cre_value_fall, f"property values -{s.cre_value_fall or 0:.0%}")]
    return ", ".join(text for shock, text in parts if shock)


def check_limits(metrics, limits):
    """Long table of every limit by entity. Status: Breach past the limit, Warning from 90% of it."""
    t = metrics.rename_axis("legal_entity").reset_index().melt("legal_entity", var_name="metric").merge(limits)
    t["used"] = np.where(t.direction == "max", t.value.abs() / t.limit, t.limit / t.value)
    t.loc[(t.direction == "min") & (t.value <= 0), "used"] = np.inf      # exhausted capital is a breach
    t["status"] = np.select([t.used > 1, t.used >= .9], ["Breach", "Warning"], "OK")
    return t


def watchlist(pos):
    """Positions with two or more early-warning signals."""
    rank = {n: i for scale in (BOND, CM) for i, n in enumerate(scale)}
    median = pos.groupby(["asset_class", "naic"]).spread_bp.transform("median")
    flags = pd.DataFrame({
        "Downgraded 2+ notches": pos.naic.map(rank) - pos.prior_naic.map(rank) >= 2,
        "Marked below 88% of book": pos.market_value < .88 * pos.book_value,
        "Paying interest in kind": pos.is_pik == 1,
        "Spread 15%+ over peers": (pos.spread_bp > 1.15 * median) & (median > 0),
        "Loan-to-value over 75%": pos.ltv > .75,
        "Debt yield under 8%": pos.debt_yield < .08,
        "Mortgage due within 24 months": (pos.asset_class == "Commercial Mortgage")
        & (pos.maturity <= AS_OF + pd.DateOffset(months=24)),
    })
    out = pos.assign(signals=flags.sum(axis=1), reasons=[
        ", ".join(flags.columns[row]) for row in flags.to_numpy()])
    return out[out.signals >= 2].sort_values(["signals", "book_value"], ascending=False)


def _performing(pos, entity, asset_class):
    return (pos.legal_entity == entity) & (pos.asset_class == asset_class) & (pos.naic != "6")


def sell(pos, entity, asset_class, amount):
    """Portfolio after selling this much (at market value) of one asset class pro rata. A negative amount buys."""
    chosen = _performing(pos, entity, asset_class)
    available = pos.loc[chosen, "market_value"].sum()
    if amount > available:
        raise ValueError(f"{amount}mm exceeds the {available:.0f}mm of {asset_class} available to fund it")
    out = pos.copy()
    out.loc[chosen, ["book_value", "market_value"]] *= 1 - amount / available
    return out


def add_deal(pos, deal, amount=None, source="Treasury"):
    """Portfolio after buying the deal, paid for by selling the source asset class, or by borrowing if it is None."""
    amount = deal["amount_mm"] if amount is None else amount
    out = pos if source is None else sell(pos, deal["legal_entity"], source, amount)
    peers = pos[pos.asset_class == deal["asset_class"]]
    row = dict(position_id="NEW DEAL", legal_entity=deal["legal_entity"], asset_class=deal["asset_class"],
               issuer=deal["issuer"], sector=deal["sector"], geography="US", currency="USD", naic=deal["naic"],
               prior_naic=deal["naic"], book_value=float(amount), market_value=float(amount),
               spread_bp=deal["spread_bp"], rate_duration=deal["rate_duration"],
               spread_duration=deal["spread_duration"], convexity=deal["rate_duration"] ** 2 / 90,
               liquidity_tier=int(peers.liquidity_tier.mode()[0]), ltv=np.nan, debt_yield=np.nan,
               maturity=pd.NaT, is_pik=0)
    return pd.concat([out, pd.DataFrame([row])], ignore_index=True)


def assess_deal(pos, liab, deriv, market, limits, deal, step=25):
    """Before/after limits, return on capital, and the largest size that causes or worsens no breach."""
    entity = deal["legal_entity"]

    required, cash_short = {}, {}
    floor = limits.set_index("metric").limit

    def limits_at(amount):
        m, stress = measure(add_deal(pos, deal, amount) if amount else pos, liab, deriv, market)
        required[amount] = stress.required_capital["Today", entity]
        own = stress.xs(entity, level="legal_entity")
        cash_short[amount] = max(0.0, (floor["stressed_liquidity"] * own.liquidity_need - own.liquid_sources).max())
        return check_limits(m.loc[[entity]], limits).set_index("metric")

    before, after = limits_at(0), limits_at(deal["amount_mm"])

    def blocking(result):
        return (result.status == "Breach") & (result.used > before.used + 1e-9)

    max_size = 0
    treasuries = pos[(pos.legal_entity == entity) & (pos.asset_class == "Treasury")].market_value.sum()
    # shortcut: sizes are scanned up to 2x the request, raise if larger allocations are ever in play
    for size in np.arange(step, min(2 * deal["amount_mm"], treasuries) + 1, step):
        if blocking(limits_at(size)).any():
            break
        max_size = int(size)
    table = before[["description", "limit", "direction", "value", "status"]].join(
        after[["value", "status"]], suffixes=("_before", "_after"))
    el_bp = 1e4 * PD[deal["naic"]] * LGD[deal["asset_class"]]
    added_capital = (required[deal["amount_mm"]] - required[0]) * floor["rbc_ratio"] / 100
    return dict(table=table, max_size=max_size, cash_short_before=cash_short[0],
                cash_short=cash_short[deal["amount_mm"]], expected_loss_bp=el_bp,
                spread_on_capital_pct=(deal["spread_bp"] - el_bp) / 100 * deal["amount_mm"] / added_capital,
                blocking=table[blocking(after)].description.tolist())


def compare_funding(pos, liab, deriv, market, limits, deal):
    """Ways to pay for the deal, each brought up to the liquidity limit, with what it earns a year over Treasuries.

    Four of them close the cash gap with a credit line; the last sells private credit for Treasuries instead."""
    entity, amount = deal["legal_entity"], deal["amount_mm"]
    floor = limits.set_index("metric").limit

    def state(book, liab):
        m, stress = measure(book, liab, deriv, market)
        own = stress.xs(entity, level="legal_entity")
        return (check_limits(m.loc[[entity]], limits).set_index("metric"), own.required_capital["Today"],
                floor["stressed_liquidity"] * own.liquidity_need - own.liquid_sources)      # by scenario; above 0 is short

    def net_spread(asset_class):
        """Average spread less expected loss, as a fraction."""
        held = pos[_performing(pos, entity, asset_class)]
        net = held.spread_bp / 1e4 - held.naic.map(PD) * held.asset_class.map(LGD)
        return (net * held.market_value).sum() / held.market_value.sum()

    before, capital_before, _ = state(pos, liab)
    earned = amount * (deal["spread_bp"] / 1e4 - PD[deal["naic"]] * LGD[deal["asset_class"]])
    borrowed = liab.copy()                                 # matched to the deal's duration, so no surrender or rate gap
    reserves = liab.reserves[entity] + amount
    borrowed["liability_duration"] = borrowed.liability_duration.astype(float)
    borrowed.loc[entity, "liability_duration"] = (
        liab.reserves[entity] * liab.liability_duration[entity] + amount * deal["rate_duration"]) / reserves
    borrowed.loc[entity, "reserves"] = reserves

    rows = []
    for name, source in [("Sell Treasuries", "Treasury"), ("Sell public corporate bonds", "Public Corporate"),
                         ("Sell private credit", "Private Credit"), ("Borrow for the deal's term", None),
                         ("Sell Treasuries, no credit line", "Treasury")]:
        try:
            book = add_deal(pos, deal, source=source)
        except ValueError:                                 # not enough of that asset class to sell
            continue
        funded, swapped = borrowed if source is None else liab, 0.0
        short = state(book, funded)[2]
        line = max(0.0, float(short.max()))
        given_up = amount * (BORROW_SPREAD_BP / 1e4 if source is None else net_spread(source))
        if name.endswith("no credit line"):
            # Cash is linear in the amount swapped, so one trial of $1mm gives the size that closes every scenario's gap.
            def swap(size):
                return sell(sell(book, entity, "Private Credit", size), entity, "Treasury", -size)
            gained = short - state(swap(1), funded)[2]
            swapped, line = float((short.clip(lower=0) / gained).max()), 0.0
            if swapped > pos[_performing(pos, entity, "Private Credit")].market_value.sum():
                continue
            book, given_up = swap(swapped), given_up + swapped * net_spread("Private Credit")
        with_line = funded.assign(credit_line=funded.get("credit_line", 0) + pd.Series(line, [entity]).reindex(liab.index, fill_value=0))
        after, capital, _ = state(book, with_line)
        blocked = (after.used > 1 + 1e-9) & (after.used > before.used + 1e-9)
        rows.append(dict(
            name=name, line=line, swapped=swapped, earned=earned, given_up=given_up, fee=line * LINE_FEE,
            gain=earned - given_up - line * LINE_FEE,
            selling_cost=(0 if source is None else amount * SELLING_COST[source]) + swapped * SELLING_COST["Private Credit"],
            added_capital=(capital - capital_before) * floor["rbc_ratio"] / 100, blocking=after[blocked].description.tolist()))
    return rows
