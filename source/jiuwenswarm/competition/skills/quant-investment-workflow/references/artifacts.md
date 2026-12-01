# Artifact schemas

- Required factor sources: `TRD_Co.csv` is the sole 49-stock universe and
  company-master truth; `TRD_Cptl.csv` is the primary capital-distribution
  source. `TRD_Cptl.Disttyp=CA` feeds announced cash dividend per share and
  `Disttyp=SD` is retained only as a stock-distribution diagnostic.
- `price_data.parquet`: cleaned daily data with `date`, `code`, official
  `name`/`sector`, OHLC, volume, amount, returns, adjusted close, status and
  price-limit fields. The workflow builds it from the same `TRD_Dalyr.csv`
  used by the canonical factor engine.
- `data_quality_report.json`: source hash, coverage, date range, missing,
  duplicates, OHLC violations, excluded rows and official-pool coverage. Runs
  also retain the original normalized-input result under
  `normalized_input_audit`.
- `factor_scores_new.parquet`: one PIT formation-date row per official stock,
  including raw/standardized factors, sector/common/composite scores, benchmark
  context, coverage, confidence, eligibility and ranks. Competition-horizon
  fields separate the no-risk base (`base_alpha_score_20d`), enhanced return
  ranking (`alpha_score_20d`, `alpha_rank_20d`), risk
  (`risk_control_score`) and Alpha-specific coverage/confidence
  (`alpha_factor_coverage`, `alpha_confidence_score`). Price synchronization
  fields are `latest_price_date`, `price_staleness_trading_days`, and
  `formation_date_price_available`. Tradability fields are
  `current_suspension_flag`, `unexplained_formation_price_missing`, and
  `tradable_on_formation_date`.
  Capital-action audit columns include `capital_distribution_per_share_365d`,
  `capital_distribution_previous_365d`, `capital_distribution_yield_365d`,
  `capital_distribution_event_count_365d`,
  `stock_distribution_ratio_365d`, `stock_distribution_event_count_365d`, and
  `dividend_data_source`.
- `factor_summary_new.json`: canonical factor configuration, benchmark/fallback,
  market regime, actual enabled weights, disabled reasons, source diagnostics,
  coverage and top/bottom rankings.
- `factor_lineage_new.json`: source-field-to-canonical-field mapping plus factor
  formula, direction and effective-date rule, including `TRD_Co` and
  `TRD_Cptl` mappings.
- `factor_coverage_new.csv`: stock-by-factor availability state, distinguishing
  available, event-not-triggered, not-applicable, disabled and true missing.
  It also records `alpha_effective_weight` and `factor_freshness_days`.
- `factor_validation_new.json`: PIT, primary-key, universe, unit, index, return,
  score-range, weight and event-empty-state validation results. Its `passed`
  field covers engineering and PIT integrity, not predictive power.
- `rolling_alpha_validation.json`: deterministic offline evidence for
  `pit_sector_20d_v4`. It contains all 92 scheduled five-market-day-step
  formation periods, stock-level suspension/tradability handling, base/formal/
  nested Alpha and diagnostic ICs, residual incremental tests, BH-FDR admission,
  five-quantile spreads, Newey-West and moving-block bootstrap statistics,
  year/sector stability, approximate non-overlapping sample size and a separate
  final holdout. Its `validation_status` reports investment evidence separately.
- `portfolio_result.csv`: final code, name, sector, weight, score, volatility
  and cash row when exposure is below one.
- `portfolio_explanation.json`: method, constraints, selected names, rejected
  names, cash and risk notes.
- `backtest_daily.csv`: competition-aligned buy-and-hold portfolio and benchmark
  daily returns and net values. Initial shares are fixed from the first
  evaluation-day actual open and valued at each daily close; there is no
  in-window rebalancing.
- `backtest_metrics.json`: first-open-to-final-close total/annualized return,
  volatility, Sharpe proxy, maximum drawdown, benchmark code/source and
  benchmark-date coverage, plus stock-level entry, exit, holding return and
  portfolio contribution.
- `investment_report.md`: concise human-readable baseline report.
- `workflow_log.json`: stage status, elapsed time, CPU time, row counts and
  artifacts.
- `resource_log.json`: stage and total runtime, process CPU/RSS and host GPU/
  VRAM boundary snapshots. Agent/model Token usage belongs to JiuwenSwarm's
  request-level log under `~/.jiuwenswarm/resource_logs/`.
- `run_summary.json`: completion status, dates, selected count and deliverables.
