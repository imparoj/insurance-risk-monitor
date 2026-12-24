<p align="center"><a href="https://imparoj.github.io/insurance-risk-monitor/"><img src="output/hero.svg" width="100%" alt="Insurance investment risk monitor: headline results and capital ratio today and under nine stress scenarios"></a></p>

<p align="center">
<img alt="Python" src="https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white">
<img alt="SQL" src="https://img.shields.io/badge/SQL-SQLite-003B57?logo=sqlite&logoColor=white">
<img alt="Market data: FRED" src="https://img.shields.io/badge/market_data-FRED-257de0">
<img alt="AI: human approved" src="https://img.shields.io/badge/AI-human_approved-008a17">
<img alt="Holdings: synthetic" src="https://img.shields.io/badge/holdings-synthetic-666666">
</p>

<p align="center"><b>Should a life insurer buy this deal, and how much?</b><br>
A working answer for investment risk teams, from messy holdings data to a committee-ready memo.</p>

<p align="center"><a href="https://imparoj.github.io/insurance-risk-monitor/output/sizer.html"><b>Try the live deal sizer</b></a> · <a href="https://imparoj.github.io/insurance-risk-monitor/output/dashboard.html"><b>Open the live dashboard</b></a> · <a href="output/memo.md">Read the memo</a> · <a href="output/validation.md">Read the validation note</a> · <a href="#run-it">Run it</a> · <a href="risk.py">See the engine</a></p>

## What it solves for an investment risk team

| The problem | What this does about it | Where |
|---|---|---|
| Exposures sit in separate systems and don't tie to the ledger | One controlled view by entity, asset class, rating, sector, geography and liquidity tier, with every break logged | `controls.sql`, `report.py` |
| The cheapest way to fund a deal is argued, not measured | Five ways to pay, each brought up to the cash limit and ranked by what the insurer keeps a year | `risk.py`: `compare_funding` |
| A deal looks good alone but strains the enterprise | Capital, liquidity, duration and concentration before and after, plus the largest size that fits | `risk.py`: `assess_deal`, `output/sizer.html` |
| Stress tests are slow to rebuild and hard to defend | Nine repeatable scenarios with stated assumptions, several sized from FRED history | `risk.py`: `scenarios` |
| "What if you're wrong about that number?" takes days to answer | Run locally, sliders for withdrawals, rates, spreads, defaults and a credit line rerun the real model in moments | `app.py` |
| Stress tests say what happens, not what it takes to fail | A reverse stress test finds how much worse each scenario must get before a limit breaks, cash runs out or regulators step in | `risk.py`: `reverse_stress` |
| Models are hard to defend when challenged | Sourced factors, a second capital calculation and a sensitivity table | `output/validation.md` |
| Limit breaches and weakening credits surface late | Limits warn at 90% of use, and a watchlist flags positions with two or more warning signs | `check_limits`, `watchlist` |
| AI saves time but is hard to govern | Quoted evidence, automatic checks, named approval and an audit log | `deal_intake.py` |
| Committee papers are assembled by hand | The memo and dashboard come from the same run, so their numbers agree | `output/memo.md`, `output/dashboard.html` |

**To use it on a real book:** replace the CSV files in `data/` with holdings, ledger, liability and derivative extracts, set your own limits in `data/limits.csv`, update the reporting date in `risk.py` and the entity names in `deal_intake.py`, and have the assumptions in `risk.py` reviewed. Add a `credit_line` column to `data/liabilities.csv` if committed credit counts as cash. Read the known limits below first.

## The example

A $350mm data center deal looks fine on capital. But if policyholders cash out during a credit recession, while bonds are getting harder to sell, the buyer runs short of cash. No size fits today: the full deal needs about **$664mm** more cash within 30 days. The [committee memo](output/memo.md) says so, with the options.

The dashboard also [compares ways to pay for it](https://imparoj.github.io/insurance-risk-monitor/output/dashboard.html#deal). Selling Treasuries with a $664mm credit line, or borrowing with a $380mm line, keeps about $6.5mm a year. Holding more Treasuries instead of a credit line would lose $13.5mm a year.

Change the size, rating, spread, insurer or a backup credit line in the [live deal sizer](https://imparoj.github.io/insurance-risk-monitor/output/sizer.html). It runs in the browser on data exported by `sizer.py`, and a test checks it against the Python engine.

[![Tour: in the deal sizer, $350mm fails for lack of cash, a $700mm credit line makes it fit, and a BB-rated CLO needs far more capital. Then the dashboard: every limit for three insurers and what needs a decision, five ways to pay for the deal, every scenario against its limits, and what it would take to fail](docs/tour.gif)](https://imparoj.github.io/insurance-risk-monitor/output/sizer.html)

> [!NOTE]
> All holdings, insurers and deals are synthetic. Limits, balance sheet inputs and default assumptions are illustrative. The market data used to size shocks is real (FRED).

## How it works

<p align="center"><img src="docs/workflow.svg" width="100%" alt="Workflow: holdings pass SQL controls, FRED history sizes the stress shocks, and AI-drafted deal terms need evidence checks and a person's approval. All three feed the risk engine, which produces the dashboard and memo."></p>

Three streams feed one engine. **Holdings** are tested in SQL, and problems are logged. **Market history** sizes the stress shocks. **New deals** are drafted by Claude, checked against the source document, and count only once a person approves.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python report.py      # writes the dashboard, deal sizer, memo and banner to output/
python app.py         # opens the dashboard at localhost:8000, with a What if tab that reruns the model
python validation.py  # writes the validation note to output/
python -m pytest -q
```

Optional: `python market.py` refreshes the FRED calibration; `python generate_data.py` rebuilds the synthetic book.

AI intake needs credentials:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python deal_intake.py extract data/term_sheet.txt
python deal_intake.py approve --by "Your Name"
python report.py
```

`extract` replaces `data/deal.json`, which ships with the same terms keyed by hand so the report runs without a key.

`app.py` answers only on your own computer and never serves `data/`. The published site has the same dashboard without the What if tab.

## Details

<details>
<summary><b>Method in brief</b></summary>

- **Capital.** Official NAIC life RBC factors, each with its source in `data/rbc_factors.csv`, including the CLO factors adopted for year-end 2026.
  Charges are after tax and use the portfolio size factor, combined as `C-4a + sqrt((C-1o + C-3a)^2 + C-1cs^2 + C-2^2)` plus operational risk.
  The ratio is capital over that amount (company action level).
- **Stress.** Baa spread and delinquency shocks move from the latest FRED value to the post-2000 peak. Other shocks are judgement.
  Credit losses and downgrades hit capital. Bond price moves do not, because insurers hold bonds at amortised cost;
  they do reduce what can be raised in a liquidity stress. Each notch of downgrade cuts what can be sold in 30 days by a quarter.
  Markets also freeze: for every 100bp the Baa spread widens, 11% less can be sold of anything but Treasuries, the rate seen in the third quarter of 2008.
- **Reverse stress.** All shocks in a scenario grow together, up to 5x, until RBC falls to 100% or cash stops covering 30 days of outflows. Downgrades spread and deepen together: at 3x, three times as many holdings fall three notches. The loss horizon stays at two years.
- **CRE refinancing.** Mortgages due within 24 months are re-underwritten at the stressed rate and value; half of any shortfall is lost.
- **New deals.** Funded from Treasuries unless stated. A deal is blocked if it causes a breach *or worsens an existing one*.
- **Funding comparison.** Five ways to pay, each brought up to the cash limit, ranked by the deal's spread less expected loss, income given up and the credit line fee.
- **AI intake.** Each field needs a verbatim quote. Code checks that the quote is in the document and the number is in the quote.
  A person approves; editing afterwards voids the approval. Every step goes to `data/audit_log.jsonl`.

</details>

<details>
<summary><b>Known limits</b></summary>

- RBC omits asset concentration charges and smaller components. Insurance, interest rate and business risk charges are inputs.
- CLOs rated 2.C to 5.C are assumed to be thin tranches, which carry a surcharge.
- How far downgrades deepen in the reverse stress test is judgement, not fitted to rating history. So is the quarter of 30-day sale capacity a holding loses per notch.
- The two crisis scenarios take two years of credit losses at once, alongside 30 days of surrenders. That makes cash look somewhat tighter than it would be.
- Holdings are duration-based, with no cash-flow, prepayment or CLO tranche models.
- Unrated holdings are treated as NAIC 6 with certain default, so two data gaps raise stress losses until fixed.
- The market freeze is set from trading volume in 2008. Volume is not the same as what one side can sell when everyone is selling, so the real freeze could be worse. The [validation note](output/validation.md) shows the evidence and the result at other strengths.
- The credit line fee, the borrowing cost and the discount on private credit sales are judgement. The [validation note](output/validation.md) shows where the answer changes.
- Quote checks prove a number is in the document, not that it is the right number. That is why a person approves.
- Approval records a typed name. A real deployment needs authenticated sign-off and a tamper-proof log.

</details>
