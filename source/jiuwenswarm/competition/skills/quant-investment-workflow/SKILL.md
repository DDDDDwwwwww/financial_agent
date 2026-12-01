---
name: quant-investment-workflow
description: Run the canonical point-in-time quantitative-investment workflow for the official 49-stock pool, including financial and analyst snapshots, explicit index benchmarking, sector-aware factor scoring, constrained portfolios, backtests, reports, and diagnostics.
---

# Quant Investment Workflow

Run the point-in-time sector-aware workflow:

```powershell
python scripts/run_workflow.py `
  --mode backtest `
  --input <normalized-stock_daily.csv> `
  --factor-data-dir <directory-containing-TRD_Co-and-TRD_Cptl> `
  --benchmark-code 000300 `
  --output <output-directory>
```

Use the Python runtime that contains `pandas`, `numpy`, `pyarrow`, and `scipy`.

For a formal competition submission, use the latest available date and do not
request future labels:

```powershell
python scripts/run_workflow.py `
  --mode live `
  --input <normalized-stock_daily.csv> `
  --factor-data-dir <directory-containing-TRD_Co-and-TRD_Cptl> `
  --benchmark-code 000300 `
  --output <fresh-output-directory>
```

## Pipeline

1. Audit the normalized daily-price input, load the official 49-stock universe
   and company master from `TRD_Co.csv`, then use `TRD_Dalyr.csv` as the
   shared factor/backtest price truth.
2. In `backtest` mode, reserve the final market trading days for a
   fixed-position out-of-sample test. In `live` mode, use the latest available
   price date and do not require or calculate a future return. A stock with a
   known active suspension is marked untradable and excluded individually;
   only an unexplained same-day price gap stops the run.
3. Load all sources from `--factor-data-dir` through `DEFAULT_FIELD_MAP`;
   normalize codes, dates and numeric fields before formulas consume them.
4. Map financial announcements, research reports and events to the next trading
   day. Use only records whose effective date is no later than the formation date.
5. Validate `TRD_Index.csv`; use the configured index for excess momentum,
   beta, residual momentum, market regime and the formal backtest benchmark.
6. Calculate financial, analyst, event, technical, risk and liquidity factors.
   For shareholder return, use announcement-aware `TRD_Cptl.csv` `CA` cash
   distributions as the primary 365-day dividend source. Keep `SD` stock
   distributions as diagnostics and use `CD_Dividend.csv` only for stocks with
   no available `TRD_Cptl` cash history; never add the two cash sources together.
7. Score factors within six configured sectors, shrink small-sector ranks toward
   pool ranks, calculate a sector-neutral common score, then combine them 75/25.
   The v4 formal competition Alpha currently equals the no-risk base Alpha.
   Short-horizon diagnostics, including `momentum_10`, remain research-only
   because none passes the family-wide BH-FDR and nested walk-forward gate.
8. Sort eligible stocks inside the portfolio module by `alpha_score_20d` by
   default, apply the selected weighting method, enforce portfolio constraints,
   and write all audit artifacts. The formal backtest buys once at the first
   evaluation-day actual open, holds without rebalancing, and values the exit at
   the final regular close. Live mode writes `competition_portfolio.csv`.
9. Before changing factor weights, consult the validation conclusions retained
   in `../factor_skill_20d_data_optimization_report.md`. Development-only
   rolling outputs, verification scripts and unit tests are intentionally not
   part of the minimal handoff.
10. Keep return ranking, risk control and data confidence as separate outputs:
    `alpha_score_20d`, `risk_control_score`, and `alpha_confidence_score`.
    Alpha confidence uses Alpha-specific effective weights and a weighted age
    of the source family actually used by each factor; it is not copied from
    composite confidence.
    The default portfolio ranks on Alpha and uses trailing volatility only in
    risk-adjusted weighting; explicit exposure remains a strategy parameter.

Never infer missing fundamentals or silently replace a missing index. Treat an
untriggered event as zero, an inapplicable factor as excluded, and a true data
gap as missing with a coverage penalty. Authorize `pool_loo` explicitly if an
index fallback is intended.

Read `references/artifacts.md` only when output schemas or field definitions are
needed.

## Important arguments

- `--input`: Required normalized `stock_daily.csv`. Every input code-date and
  OHLC/volume/amount value must agree with canonical `TRD_Dalyr.csv`; the
  latter remains the factor and backtest price truth.
- `--output`: Output directory; defaults to `output/baseline-run`.
- `--mode`: `backtest` (default) or `live`. Use `live` for the formal
  competition-date portfolio.
- `--formation-date`: Optional explicit formation date. Without it, `backtest`
  uses the date immediately before its held-out window and `live` uses the
  latest available price date.
- `--factor-data-dir`: Required; one directory containing
  `TRD_Co.csv` (official universe), `TRD_Cptl.csv` (capital distributions),
  `TRD_Dalyr.csv`, `TRD_Index.csv`, and the other factor CSVs.
- `--benchmark-code`: Explicit market index; defaults to `000300`.
- `--benchmark-fallback`: Use `error` by default or explicitly authorize `pool_loo`.
- `--sector-config`: Optional JSON code-to-sector overrides.
- `--test-days`: Out-of-sample backtest days; defaults to 20.
- `--top-n`: Maximum selected stocks; defaults to 10.
- `--weight-method`: `equal`, `score`, or `risk_adjusted` (default).
- `--max-weight`: Single-name cap; defaults to 0.20.
- `--max-sector-weight`: Sector cap; defaults to 0.40.
- `--gross-exposure`: Maximum invested fraction; defaults to 1.0.
- `--selection-score`: `alpha_score_20d` (default) or `composite_score`.

- `--start-date` / `--end-date`: Optional price-data boundaries.

After execution, require `run_summary.json` to contain `status: completed`
and `factor_validation_new.json` to contain `passed: true`. The `_new` suffix
is retained only for output-schema compatibility; `factor_skill.py` is now the
only factor engine.

Rebuild the deterministic offline v4 Alpha evidence from the same file when
historical validation is required:

```powershell
python scripts/factor_skill.py --rolling-alpha-validation `
  --formation-step-days 5 `
  --factor-data-dir ../train_data/data_only_related_Co `
  --benchmark-code 000300 `
  --output output/final-run
```

This command uses the configured benchmark's market calendar, requires at least
252 historical market trading days, forms a new test every five market days,
and requires exactly 20 known future market trading days for each historical
formation date. A missing stock entry or exit price invalidates only that
stock's label rather than deleting the market date. Diagnostic admission uses
only earlier completed labels, applies a 10% BH-FDR gate across the complete
diagnostic family, and reports a separate final holdout. `passed: true` in
`factor_validation_new.json` means engineering/PIT integrity only; investment
evidence is reported separately in `rolling_alpha_validation.json`. It is an
offline audit, not a competition-date prediction step.
Treat outputs as a research workflow, not investment advice.
