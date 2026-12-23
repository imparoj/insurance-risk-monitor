# Model validation note

As of November 30, 2026. Synthetic portfolio, fictional companies. Written by the model's developer, so it is **not an independent validation**. It records what was checked, what moves the answer, and where the model should not be trusted.

## What the model is for

Monitoring limits, comparing stress scenarios and sizing a new investment before committee. It is not a statutory RBC filing, a pricing model or a reserve model.

## What was checked

| Check | Result |
|---|---|
| Capital factors against official NAIC documents | Every bond, CLO, mortgage, equity and residual factor agrees. The source is listed beside each one in [`rbc_factors.csv`](../data/rbc_factors.csv). |
| Capital formula against NAIC form LR031 | Taxes, portfolio size factor, covariance and operational risk follow the form. |
| Second calculation of required capital, written separately | Agrees for every legal entity. Runs with the tests. |
| Stress, refinancing and migration losses | Agree with hand calculations. Run with the tests. |
| Reverse stress test | Re-running each breaking point gives a ratio within 1% of the failure line. Runs with the tests. |
| Data controls | All seven planted errors are found. |
| AI term sheet intake | Evidence checks and approval tested with a stand-in. **Accuracy on live documents has not been measured.** |

### Corrections made during this review

- US Treasuries were charged 0.158%. They are exempt, so the charge is now zero.
- Taxes, the portfolio size factor and operational risk were missing. All three are now included.
- CLOs used ordinary bond factors. They now use the factors the NAIC adopted for year-end 2026.

## What moves the answer

One assumption changed at a time. RBC and liquidity show the weakest legal entity. Deal size is the largest part of the $350mm deal that fits. Cash needed is what the buyer must be able to raise within 30 days, on top of today, for the full deal to meet its liquidity limit.

| Change | RBC today | RBC stressed | Liquidity stressed | Breaches | Deal size | Cash needed |
|---|---|---|---|---|---|---|
| **Model as built** | 357% | 291% | 0.82x | 7 | none | $792mm |
| Default rates doubled | 357% | 263% | 0.82x | 9 | none | $802mm |
| Loss severity up by a quarter | 357% | 285% | 0.82x | 7 | none | $794mm |
| Half of today's 30-day sale capacity | 357% | 291% | 0.41x | 7 | none | $2308mm |
| Only non-Treasury sale capacity halved | 357% | 291% | 0.62x | 7 | none | $1618mm |
| Sale haircuts doubled | 357% | 291% | 0.80x | 7 | none | $900mm |
| Downgrades cut sale capacity twice as much | 357% | 291% | 0.80x | 7 | none | $902mm |
| Combined crisis scenario left out | 357% | 291% | 0.83x | 6 | none | $665mm |
| No market freeze when spreads widen | 357% | 291% | 0.94x | 6 | none | $312mm |
| Market freeze twice as strong | 357% | 291% | 0.63x | 7 | none | $1271mm |
| Whole refinancing shortfall lost | 357% | 291% | 0.82x | 7 | none | $792mm |
| No portfolio size factor | 417% | 345% | 0.82x | 7 | none | $792mm |
| No thin-tranche CLO surcharge | 357% | 293% | 0.82x | 7 | none | $792mm |
| Two unrated holdings treated as 2.B, not NAIC 6 | 357% | 291% | 0.82x | 7 | none | $785mm |

Sizes are tested in $25mm steps up to twice the request.

**Main finding:** the deal fails on cash, not on credit or capital, and no tested assumption makes it fit. How much cash it needs depends heavily on how markets freeze, what can be sold in 30 days and at what discount. Those inputs are judgement, so they are the first thing to replace with real data.

## New CLO capital factors

The NAIC adopted separate CLO factors in 2026. They are lower than bond factors for the safest tranches and far higher below investment grade.

| NAIC category | Bond factor | CLO factor |
|---|---|---|
| 1.A | 0.16% | 0.04% |
| 1.F | 0.82% | 0.17% |
| 2.B | 1.52% | 3.24% |
| 3.B | 4.54% | 25.15% |
| 4.B | 9.54% | 42.31% |

| Legal entity | RBC ratio, old factors | RBC ratio, new factors |
|---|---|---|
| Sample Life | 400.7% | 402.5% |
| Sample Annuity | 367.8% | 369.9% |
| Sample Reinsurance | 355.9% | 357.3% |

The effect is small here because this portfolio holds mostly senior tranches. A mezzanine-heavy portfolio would look very different.

## Where not to trust it

| Limitation | Likely effect |
|---|---|
| Default rates, loss severities, sale capacity and haircuts are judgement, not estimated from data | Stress losses and liquidity could be off in either direction; see the table above |
| Asset concentration charge is omitted | Required capital is too low, most of all for concentrated books |
| Insurance, interest rate and business risk charges are inputs, assumed after tax | Capital is only as good as those inputs |
| Tax relief on stress losses is ignored | Stressed capital is too low |
| Duration-based price moves; no cash-flow, prepayment or CLO tranche model | Weakest for large rate moves, mortgages and structured credit |
| CLOs rated 2.C to 5.C are assumed to be thin tranches | Capital is overstated for thick tranches |
| In the reverse stress test, the share downgraded and the notches they fall both grow with severity | Judgement, not fitted to rating history. It decides where capital fails in extreme credit shocks |
| The two crisis scenarios take two years of credit losses at once, alongside 30 days of surrenders | Cash looks somewhat tighter than it would be |
| How fast markets freeze as spreads widen (15% less can be sold per 100bp) is judgement | Cash could be off in either direction; see the two freeze rows above |
| One default multiplier per asset class, with no correlation between names | Clustered losses are understated |

## Before real use

1. Independent validation by someone who did not build it.
2. Default, severity and liquidity assumptions estimated from the company's own experience.
3. Reconciliation of required capital to the last filed RBC report.
4. Measured accuracy for the AI step on real, varied term sheets.