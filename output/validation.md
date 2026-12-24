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
| Funding comparison | Credit line sizes and yearly gains agree with separate arithmetic; the no-line option lands exactly on the cash limit. Runs with the tests. |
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
| **Model as built** | 357% | 291% | 0.86x | 6 | none | $664mm |
| Default rates doubled | 357% | 263% | 0.85x | 8 | none | $675mm |
| Loss severity up by a quarter | 357% | 285% | 0.86x | 6 | none | $667mm |
| Half of today's 30-day sale capacity | 357% | 291% | 0.43x | 7 | none | $2245mm |
| Only non-Treasury sale capacity halved | 357% | 291% | 0.63x | 7 | none | $1554mm |
| Sale haircuts doubled | 357% | 291% | 0.83x | 7 | none | $780mm |
| Downgrades cut sale capacity twice as much | 357% | 291% | 0.83x | 7 | none | $782mm |
| Combined crisis scenario left out | 357% | 291% | 0.89x | 6 | none | $528mm |
| No market freeze when spreads widen | 357% | 291% | 0.94x | 6 | none | $312mm |
| Market freeze at the 2008 full-year rate | 357% | 291% | 0.91x | 6 | none | $462mm |
| Market freeze twice as strong | 357% | 291% | 0.63x | 7 | none | $1015mm |
| Whole refinancing shortfall lost | 357% | 291% | 0.86x | 6 | none | $664mm |
| No portfolio size factor | 417% | 345% | 0.86x | 6 | none | $664mm |
| No thin-tranche CLO surcharge | 357% | 293% | 0.86x | 6 | none | $664mm |
| Two unrated holdings treated as 2.B, not NAIC 6 | 357% | 291% | 0.86x | 6 | none | $657mm |

Sizes are tested in $25mm steps up to twice the request.

**Main finding:** the deal fails on cash, not on credit or capital, and no tested assumption makes it fit. How much cash it needs depends heavily on how markets freeze, what can be sold in 30 days and at what discount. Apart from the freeze, those inputs are judgement, so they are the first thing to replace with real data.

## Evidence for the market freeze

How much investment-grade corporate bond trading fell, against how much the Baa spread widened (quarterly or annual average):

| Period | Trading volume, $bn | Change on 2007 | Baa spread | Fall per 100bp |
|---|---|---|---|---|
| Q2 2008 | 571, from 609 | -6.2% | +146bp | 4.2% |
| **Q3 2008 (used)** | 429, from 513 | -16.3% | +145bp | **11.2%** |
| Year 2008 | 2,028, from 2,227 | -9.0% | +193bp | 4.7% |
| Year 2009 | 2,865, from 2,227 | +28.6% | +218bp | none: it rose |

The model uses the worst quarter, as its market shocks use the worst point in their history. The evidence is thin: one crisis, a few observations, and volume recovered in 2009 while spreads were still wide. It also measures trading, not how much one side can sell in a rush.

Selling also cost more. The Federal Reserve reports investment-grade costs rising from about 0.3% to nearly 0.9% in March 2020. The model's 4% discount on public bonds already covers that.

Sources: FINRA TRACE volume as reported by MarketAxess ([Q2 2008](https://www.sec.gov/Archives/edgar/data/0001278021/000095012308008710/y64100e10vq.htm), [Q3 2008](https://www.sec.gov/Archives/edgar/data/0001278021/000095012308014074/y72252e10vq.htm), [2008](https://www.sec.gov/Archives/edgar/data/0001278021/000095012309003922/y74924e10vk.htm), [2009](https://www.sec.gov/Archives/edgar/data/0001278021/000095012310017821/y82820e10vk.htm)); [Baa spread, FRED](https://fred.stlouisfed.org/series/BAA10Y); [selling costs, Federal Reserve](https://www.federalreserve.gov/econres/notes/feds-notes/the-corporate-bond-market-crises-and-the-government-response-20201007.html).

## Assumptions behind the funding comparison

| Assumption | Value | Basis |
|---|---|---|
| Yearly fee on an undrawn credit line | 0.45% | Judgement. A web search reported 0.20% to 0.45% in [F&G's 2025 annual report](https://www.sec.gov/Archives/edgar/data/1934850/000193485026000026/fg-20251231.htm); not confirmed in the filing itself |
| Borrowing cost over Treasuries | 40bp | Judgement. A search reported FHLBank Boston's two-year advances about 8bp over Treasuries in May 2026; longer terms and collateral cost more |
| Cost of selling public corporate bonds | 0.3% | [Federal Reserve](https://www.federalreserve.gov/econres/notes/feds-notes/the-corporate-bond-market-crises-and-the-government-response-20201007.html), average cost in calm markets |
| Cost of selling private credit | 6% | Judgement. Reported sales range from 89% to 99% of value |

**What holds up:** paying for the deal without a credit line loses $13.5mm a year, before any selling cost. Selling Treasuries with a line pays unless the fee passes 1.4% a year.

**What does not:** selling Treasuries and borrowing are nearly equal. Borrowing becomes cheaper once the line fee passes 0.49%, because it needs a smaller line.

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
| The market freeze comes from trading volume, which counts buyers and sellers together | Cash is overstated if insurers all sell at once; see the evidence above |
| A credit line counts as cash in full | Banks may pull back or a downgrade may close the line, just when it is needed |
| Funding comparison ignores tax, the capital effect of selling below book value, and mortgages pledged against borrowing | Selling private credit and borrowing both look somewhat better than they are |
| One default multiplier per asset class, with no correlation between names | Clustered losses are understated |

## Before real use

1. Independent validation by someone who did not build it.
2. Default, severity and liquidity assumptions estimated from the company's own experience.
3. Reconciliation of required capital to the last filed RBC report.
4. Measured accuracy for the AI step on real, varied term sheets.