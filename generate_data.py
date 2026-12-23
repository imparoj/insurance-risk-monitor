"""Build the SYNTHETIC general account in data/. Seeded, so output is reproducible.

Errors are planted on purpose (see `plant_errors`) to give the data controls something to find.
"""
import numpy as np
import pandas as pd

AS_OF = pd.Timestamp("2026-11-30")
ENTITIES = {"Sample Life": 30_000, "Sample Annuity": 20_000, "Sample Reinsurance": 10_000}  # book value, $mm

# weight, positions per $10bn, designations, spread bp, rate duration, spread duration, liquidity tier, sectors
CLASSES = {
    "Treasury":         (.07, 6, ["1.A"], 0, 9.0, 0.0, 1, ["Government"]),
    "Public Corporate": (.34, 50, ["1.C", "1.F", "1.G", "2.A", "2.B", "2.C", "3.A", "3.C"], 115, 7.5, 7.3, 2,
                         ["Utilities", "Healthcare", "Technology", "Financials", "Energy", "Industrials"]),
    "Private Credit":   (.17, 30, ["1.G", "2.A", "2.B", "2.C", "3.B", "4.B"], 260, 3.2, 4.6, 4,
                         ["Software", "Healthcare", "Infrastructure", "Business Services", "Asset-Based Finance"]),
    "CLO":              (.09, 18, ["1.A", "1.C", "1.F", "2.B"], 165, 0.2, 4.2, 3, ["Corporate Loans"]),
    "Consumer ABS":     (.07, 14, ["1.A", "1.D", "1.F", "2.B", "3.B"], 175, 2.3, 2.4, 3,
                         ["Auto", "Credit Card", "Unsecured Consumer"]),
    "RMBS":             (.06, 10, ["1.A", "1.B", "1.D"], 140, 5.2, 5.0, 3, ["Residential"]),
    "CMBS":             (.05, 10, ["1.A", "1.D", "2.B"], 200, 4.3, 4.2, 3, ["Office", "Multifamily", "Industrial RE"]),
    "Commercial Mortgage": (.12, 26, ["CM1", "CM2", "CM3", "CM4"], 235, 3.6, 3.8, 4,
                            ["Office", "Multifamily", "Industrial RE", "Retail", "Hotel"]),
    "CLO/ABS Residual": (.01, 4, ["RESIDUAL"], 900, 0.0, 0.0, 4, ["Corporate Loans", "Unsecured Consumer"]),
    "Alternatives":     (.02, 6, ["EQUITY"], 0, 0.0, 0.0, 4, ["Private Equity", "Infrastructure"]),
}
TILT = {("Sample Life", "CMBS"): .02, ("Sample Life", "CLO"): -.02, ("Sample Annuity", "CLO"): .03,
        ("Sample Annuity", "Commercial Mortgage"): -.03, ("Sample Reinsurance", "Private Credit"): .03,
        ("Sample Reinsurance", "Public Corporate"): -.03}
SKEW = {1: [1], 3: [.5, .3, .2], 4: [.4, .35, .2, .05], 5: [.3, .25, .25, .15, .05],
        6: [.12, .22, .28, .22, .1, .06], 8: [.12, .16, .18, .2, .18, .11, .03, .02]}


def positions(rng):
    rows = []
    for entity, total in ENTITIES.items():
        for cls, (weight, density, naics, spread, dur, sdur, tier, sectors) in CLASSES.items():
            weight += TILT.get((entity, cls), 0)
            n = max(2, round(density * total / 10_000))
            for bv in rng.dirichlet(np.full(n, 4.0)) * weight * total:
                k = rng.choice(len(naics), p=SKEW[len(naics)])
                is_cml = cls == "Commercial Mortgage"
                foreign = cls in ("Public Corporate", "Private Credit") and rng.random() < .14
                stress = k / max(1, len(naics) - 1)
                rows.append(dict(
                    position_id=f"P{len(rows) + 1:04d}", legal_entity=entity, asset_class=cls,
                    issuer="US Treasury" if cls == "Treasury" else f"{cls} Issuer {rng.integers(1, 90):02d}",
                    sector=rng.choice(sectors), geography=rng.choice(["UK", "Eurozone"]) if foreign else
                    rng.choice(["US Northeast", "US South", "US Midwest", "US West"]),
                    currency="USD", naic=naics[k], prior_naic=naics[k], book_value=round(bv, 2),
                    market_value=round(bv * rng.normal(.98 - .06 * stress, .025), 2),
                    spread_bp=round(spread * (.7 + 1.1 * stress) * rng.uniform(.9, 1.1)),
                    rate_duration=round(dur * rng.uniform(.75, 1.25), 2),
                    spread_duration=round(sdur * rng.uniform(.75, 1.25), 2),
                    convexity=round(-1.2 if cls == "RMBS" else dur ** 2 / 90, 2), liquidity_tier=tier,
                    ltv=round(rng.normal(.55 + .22 * stress, .05), 3) if is_cml else np.nan,
                    debt_yield=round(rng.normal(.115 - .035 * stress, .008), 4) if is_cml else np.nan,
                    maturity=(AS_OF + pd.Timedelta(days=int(rng.integers(90, 2800)))).date(),
                    is_pik=int(cls == "Private Credit" and rng.random() < .04 + .15 * stress),
                    valuation_date=(AS_OF - pd.Timedelta(days=int(rng.integers(0, 60 if tier == 4 else 2)))).date()))
                if foreign:
                    rows[-1]["currency"] = {"UK": "GBP", "Eurozone": "EUR"}[rows[-1]["geography"]]
    df = pd.DataFrame(rows)
    # Recent downgrades, so rating-migration surveillance has a signal.
    for cls, old, new in [("Private Credit", "2.B", "3.B"), ("Private Credit", "2.C", "4.B"),
                          ("Public Corporate", "2.A", "2.C"), ("Commercial Mortgage", "CM2", "CM4")]:
        hit = df.index[(df.asset_class == cls) & (df.naic == new)][:3]
        df.loc[hit, "prior_naic"] = old
        df.loc[hit, "market_value"] = (df.loc[hit, "book_value"] * .83).round(2)
    return df


def plant_errors(df):
    corp = df.index[df.asset_class == "Public Corporate"]
    priv = df.index[df.asset_class == "Private Credit"]
    df.loc[corp[4], "market_value"] *= 100                      # price loaded in cents
    df["naic"] = df["naic"].astype(object)
    df.loc[corp[11], "naic"] = None                             # designation missing
    df.loc[priv[3], "naic"] = "BBB-"                            # wrong rating scale
    df.loc[priv[7], "valuation_date"] = (AS_OF - pd.Timedelta(days=210)).date()   # stale mark
    return pd.concat([df, df.loc[[corp[20], priv[9]]]], ignore_index=True)        # loaded twice


if __name__ == "__main__":
    df = positions(np.random.default_rng(7))

    ledger = df.groupby(["legal_entity", "asset_class"], as_index=False).book_value.sum()
    # One genuine break the controls must surface but not fix.
    ledger.loc[(ledger.legal_entity == "Sample Annuity") & (ledger.asset_class == "CMBS"), "book_value"] += 18.4
    ledger.round(2).to_csv("data/ledger.csv", index=False)

    hedges = [dict(legal_entity=e, instrument="FX swap", notional=round(v, 1), dv01=0.0)
              for e, v in df[df.currency != "USD"].groupby("legal_entity").market_value.sum().items()]
    # dv01: $mm gained per 1bp fall in rates (receive-fixed swaps extend asset duration)
    hedges += [dict(legal_entity=e, instrument="Receive-fixed swap", notional=n, dv01=d)
               for e, n, d in [("Sample Life", 4000, 3.2), ("Sample Annuity", 1500, 0.9),
                               ("Sample Reinsurance", 900, 0.8)]]
    pd.DataFrame(hedges).to_csv("data/derivatives.csv", index=False)

    pd.DataFrame([  # $mm; c2/c3a/c4a are the non-asset RBC components, taken as given
        ("Sample Life", 26_700, 6.0, 6_000, 3_150, 260, 240, 60),
        ("Sample Annuity", 17_900, 4.7, 8_200, 2_000, 60, 210, 40),
        ("Sample Reinsurance", 8_950, 5.6, 1_800, 1_080, 120, 80, 20),
    ], columns=["legal_entity", "reserves", "liability_duration", "surrenderable", "tac", "c2", "c3a", "c4a"]
    ).to_csv("data/liabilities.csv", index=False)

    plant_errors(df).to_csv("data/positions.csv", index=False)
    print(f"{len(df)} positions, ${df.book_value.sum():,.0f}mm book value")
