# Investment risk memo: Halyard Data Infrastructure Holdings LLC

As of November 30, 2026. Synthetic portfolio, fictional companies.

## Recommendation

**Do not approve $350mm as proposed.** At that size Sample Life breaches, or further breaches:
- Lowest 30-day liquidity coverage across stress scenarios (x)

**No size fits while funded from Treasuries.**
To buy $350mm and meet its liquidity limit, Sample Life must first be able to raise about **$664mm more within 30 days**; it is already $380mm short without the deal.

Terms: NAIC 2.C, 285bp spread, 13.5bp expected annual loss, 40% loss-adjusted spread on the capital it adds, held at the RBC limit (before tax and expenses).
Source of terms: keyed by hand.

## Ways to pay for it

Each option is brought up to the liquidity limit, including the shortfall that exists before the deal. $mm, before tax.

| How it is paid for | Credit line needed | Kept a year | One-off selling cost | Added capital | Limits |
|---|---|---|---|---|---|
| Sell Treasuries | 664 | 6.5 | 0.0 | 23.5 | Fits |
| Sell public corporate bonds | 429 | 3.4 | 1.1 | 8.3 | Fits |
| Sell private credit | 380 | -2.0 | 21.0 | -4.5 | Breach: Absolute asset-liability duration gap in years |
| Borrow for the deal's term | 380 | 6.4 | 0.0 | 23.5 | Fits |
| Sell Treasuries, no credit line (swaps $818mm of private credit into Treasuries) | none | -13.5 | 49.0 | -41.2 | Breach: Absolute asset-liability duration gap in years |

*Kept a year* is the deal's spread over Treasuries less expected loss, income given up, and a 0.45% fee on the credit line. Borrowing is assumed to cost 40bp over Treasuries. Both are judgement. Options within about $1mm of each other are too close to separate.

## Effect on Sample Life

| Measure | Limit | Before | After | Status after |
|---|---|---|---|---|
| Below-investment-grade bonds (NAIC 3-6) % of book value | max 6 | 4.30 | 4.30 | OK |
| Commercial mortgages + CMBS % of book value | max 20 | 19.00 | 19.01 | Warning |
| Liquidity tier 4 % of book value | max 34 | 32.00 | 33.18 | Warning |
| Residual tranches + alternatives % of book value | max 3.5 | 3.00 | 3.00 | OK |
| Largest non-government issuer % of book value | max 1.5 | 1.30 | 1.30 | OK |
| Absolute asset-liability duration gap in years | max 0.5 | 0.49 | 0.45 | Warning |
| RBC ratio today (company action level) % | min 350 | 402.53 | 399.11 | OK |
| Lowest RBC ratio across stress scenarios % | min 275 | 333.77 | 330.03 | OK |
| Lowest 30-day liquidity coverage across stress scenarios (x) | min 1.5 | 1.351 | 1.240 | Breach |

## Existing breaches across the group

- **Sample Reinsurance**: Liquidity tier 4 % of book value is 35.00 against a limit of 34.
- **Sample Annuity**: Largest non-government issuer % of book value is 1.87 against a limit of 1.5.
- **Sample Reinsurance**: Largest non-government issuer % of book value is 1.86 against a limit of 1.5.
- **Sample Annuity**: Absolute asset-liability duration gap in years is 0.89 against a limit of 0.5.
- **Sample Annuity**: Lowest 30-day liquidity coverage across stress scenarios (x) is 0.856 against a limit of 1.5.
- **Sample Life**: Lowest 30-day liquidity coverage across stress scenarios (x) is 1.351 against a limit of 1.5.

## Stress view

The lowest RBC ratio is 291% at Sample Reinsurance under *Credit recession*. The lowest 30-day liquidity coverage is 0.86x at Sample Annuity under *Combined crisis*.

Reverse stress: the closest point of failure is Sample Annuity at 0.89x the *Combined crisis* shocks (26.8% surrender, dollar -4%, rates +178bp, Baa spread +134bp, defaults up to x5.4, equity -31%, downgrades of 1.0 notches), when cash no longer covers 30 days of outflows.
Without the new deal, the closest for Sample Life, the proposed buyer, is 1.23x *Combined crisis*.

## Data caveats

7 data exceptions are open or treated:
- Duplicate position, P0039 (2 copies): extra copies dropped
- Duplicate position, P0178 (2 copies): extra copies dropped
- Invalid NAIC designation, P0030 (missing): treated as naic 6 until fixed
- Invalid NAIC designation, P0172 (BBB-): treated as naic 6 until fixed
- Price outside 40-160% of book, P0023 (9835.0% of book): book value used as market value
- Valuation older than 95 days, P0176 (2026-05-04): mark used; needs refresh
- Book value does not tie to ledger, Sample Annuity / CMBS (-18.4 $mm vs ledger): open: not adjusted
