"""Competition-aligned fixed-position out-of-sample backtest."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


def _metrics(returns: pd.Series):
    returns = returns.fillna(0)
    equity = (1 + returns).cumprod()
    equity_with_initial = pd.concat(
        [pd.Series([1.0]), equity.reset_index(drop=True)],
        ignore_index=True,
    )
    total_return = float(equity.iloc[-1] - 1) if len(equity) else 0.0
    annualized_return = (
        float(equity.iloc[-1] ** (252 / len(equity)) - 1) if len(equity) else 0.0
    )
    volatility = float(returns.std(ddof=0) * np.sqrt(252))
    max_drawdown = (
        float(
            (
                1
                - equity_with_initial
                / equity_with_initial.cummax()
            ).max()
        )
        if len(equity)
        else 0.0
    )
    sharpe = annualized_return / volatility if volatility else 0.0
    return {
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": volatility,
        "max_drawdown": max_drawdown,
        "sharpe_proxy": sharpe,
    }


def run_backtest(
    data,
    portfolio,
    formation_date,
    output: Path,
    *,
    benchmark_returns: pd.DataFrame | None = None,
    benchmark_code: str | None = None,
    allow_pool_benchmark: bool = False,
):
    required_price_columns = {"date", "code", "open", "close"}
    missing_price_columns = required_price_columns - set(data)
    if missing_price_columns:
        raise ValueError(
            f"backtest price data missing columns: {sorted(missing_price_columns)}"
        )
    test = data[data["date"] > formation_date].copy()
    if test.empty:
        raise ValueError("no out-of-sample rows after formation date")
    test["date"] = pd.to_datetime(test["date"], errors="coerce")
    if test[["date", "code"]].duplicated().any():
        raise ValueError("backtest price data contains duplicate date + code keys")
    evaluation_dates = pd.DatetimeIndex(sorted(test["date"].dropna().unique()))
    entry_date = evaluation_dates[0]
    exit_date = evaluation_dates[-1]
    weights = (
        portfolio[portfolio["code"] != "CASH"]
        .set_index("code")["weight"]
        .astype(float)
    )
    if weights.empty:
        raise ValueError("portfolio contains no invested securities")
    if (weights < 0).any() or float(weights.sum()) > 1.0 + 1e-8:
        raise ValueError("portfolio weights must be non-negative and sum to at most one")
    available_codes = set(test["code"])
    missing_portfolio_codes = sorted(set(weights.index) - available_codes)
    if missing_portfolio_codes:
        raise ValueError(
            "backtest price data is missing selected portfolio codes: "
            f"{missing_portfolio_codes}"
        )
    entry = test[test["date"] == entry_date].set_index("code")
    entry_open = pd.to_numeric(
        entry["open"].reindex(weights.index), errors="coerce"
    )
    if entry_open.isna().any() or (entry_open <= 0).any():
        invalid = entry_open[entry_open.isna() | (entry_open <= 0)].index.tolist()
        raise ValueError(
            "selected securities lack valid first-evaluation-day open prices: "
            f"{invalid}"
        )
    close = (
        test.pivot(index="date", columns="code", values="close")
        .sort_index()
        .reindex(index=evaluation_dates, columns=weights.index)
        .apply(pd.to_numeric, errors="coerce")
        .ffill()
    )
    if close.isna().any().any() or (close <= 0).any().any():
        invalid = close.columns[
            close.isna().any(axis=0) | (close <= 0).any(axis=0)
        ].tolist()
        raise ValueError(
            "selected securities lack valid evaluation-window close prices: "
            f"{invalid}"
        )

    initial_shares = weights / entry_open
    cash_weight = max(0.0, 1.0 - float(weights.sum()))
    portfolio_nav = close.mul(initial_shares, axis=1).sum(axis=1) + cash_weight
    portfolio_return = portfolio_nav.pct_change()
    portfolio_return.iloc[0] = portfolio_nav.iloc[0] - 1.0

    if benchmark_returns is None:
        if benchmark_code is not None and not allow_pool_benchmark:
            raise ValueError(
                "an explicit benchmark series is required when benchmark_code is set"
            )
        pool_open = (
            test[test["date"] == entry_date]
            .drop_duplicates("code")
            .set_index("code")["open"]
            .apply(pd.to_numeric, errors="coerce")
        )
        pool_codes = sorted(
            set(pool_open[pool_open.notna() & (pool_open > 0)].index)
        )
        if not pool_codes:
            raise ValueError("pool benchmark has no valid entry-day open prices")
        pool_close = (
            test.pivot(index="date", columns="code", values="close")
            .sort_index()
            .reindex(index=evaluation_dates, columns=pool_codes)
            .apply(pd.to_numeric, errors="coerce")
            .ffill()
        )
        if pool_close.isna().any().any() or (pool_close <= 0).any().any():
            raise ValueError("pool benchmark contains missing or invalid close prices")
        pool_shares = (1.0 / len(pool_codes)) / pool_open.reindex(pool_codes)
        benchmark_nav = pool_close.mul(pool_shares, axis=1).sum(axis=1)
        benchmark_return = benchmark_nav.pct_change()
        benchmark_return.iloc[0] = benchmark_nav.iloc[0] - 1.0
        benchmark_source = (
            "authorized_pool_equal_weight_open_to_close_fallback"
            if allow_pool_benchmark
            else "pool_equal_weight_open_to_close"
        )
        benchmark_coverage = 1.0
    else:
        required = {"date", "benchmark_open", "benchmark_close"}
        missing = required - set(benchmark_returns)
        if missing:
            raise ValueError(f"benchmark series missing columns: {sorted(missing)}")
        explicit = benchmark_returns.copy()
        explicit["date"] = pd.to_datetime(explicit["date"], errors="coerce")
        if explicit.duplicated("date").any():
            raise ValueError("benchmark series contains duplicate dates")
        explicit = explicit.set_index("date")
        benchmark_open = pd.to_numeric(
            explicit["benchmark_open"].reindex(evaluation_dates),
            errors="coerce",
        )
        benchmark_close = pd.to_numeric(
            explicit["benchmark_close"].reindex(evaluation_dates),
            errors="coerce",
        )
        benchmark_coverage = float(
            (benchmark_open.notna() & benchmark_close.notna()).mean()
        )
        if benchmark_coverage < 0.98:
            raise ValueError(
                f"benchmark coverage {benchmark_coverage:.2%} is below 98% "
                "in the out-of-sample window"
            )
        if (
            benchmark_open.iloc[0] <= 0
            or benchmark_close.isna().any()
            or (benchmark_close <= 0).any()
        ):
            raise ValueError("benchmark contains invalid entry open or close prices")
        benchmark_nav = benchmark_close / benchmark_open.iloc[0]
        benchmark_return = benchmark_nav.pct_change()
        benchmark_return.iloc[0] = benchmark_nav.iloc[0] - 1.0
        benchmark_source = "TRD_Index.index_open_to_index_close"

    result = pd.DataFrame(
        {
            "date": evaluation_dates,
            "portfolio_return": portfolio_return,
            "benchmark_return": benchmark_return,
            "portfolio_nav": portfolio_nav,
            "benchmark_nav": benchmark_nav,
        }
    )
    result.to_csv(output / "backtest_daily.csv", index=False, encoding="utf-8-sig")
    exit_close = close.loc[exit_date]
    security_return = exit_close / entry_open - 1.0
    contribution = security_return * weights
    names = (
        portfolio[portfolio["code"] != "CASH"]
        .drop_duplicates("code")
        .set_index("code")["name"]
        .reindex(weights.index)
    )
    attribution = [
        {
            "code": code,
            "name": names.loc[code],
            "weight": float(weights.loc[code]),
            "entry_open": float(entry_open.loc[code]),
            "exit_close": float(exit_close.loc[code]),
            "security_return": float(security_return.loc[code]),
            "portfolio_contribution": float(contribution.loc[code]),
        }
        for code in weights.index
    ]
    metrics = {
        "formation_date": pd.Timestamp(formation_date).date().isoformat(),
        "test_start": entry_date.date().isoformat(),
        "test_end": exit_date.date().isoformat(),
        "test_days": len(result),
        "price_rule": (
            "evaluation_first_day_actual_open_to_"
            "evaluation_last_day_regular_close"
        ),
        "rebalancing": "none_after_entry",
        "benchmark_code": benchmark_code,
        "benchmark_source": benchmark_source,
        "benchmark_coverage": benchmark_coverage,
        "portfolio": _metrics(result["portfolio_return"]),
        "benchmark": _metrics(result["benchmark_return"]),
        "holding_period_attribution": attribution,
    }
    (output / "backtest_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result, metrics
