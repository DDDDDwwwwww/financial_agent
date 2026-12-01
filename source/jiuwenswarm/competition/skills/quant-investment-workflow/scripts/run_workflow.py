#!/usr/bin/env python3
"""Official-pool workflow for either research backtests or live submissions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import run_backtest
from data_skill import run_data_skill
from final_output import build_final_outputs
from factor_skill import (
    load_benchmark_returns,
    load_workflow_price_data,
    run_factor_skill,
)
from portfolio_skill import run_portfolio_skill
from stage_logger import StageLogger


def _pct(value: float) -> str:
    return f"{value:.2%}"


def write_report(
    output: Path,
    quality: dict,
    factor_summary: dict,
    portfolio: pd.DataFrame,
    explanation: dict,
    metrics: dict,
) -> None:
    holdings = portfolio[portfolio["code"] != "CASH"]
    score_column = explanation.get("selection_score", "composite_score")
    holding_rows = "\n".join(
        f"| {row.code} | {row['name']} | {row.sector} | {row.weight:.2%} | "
        f"{row[score_column]:.3f} |"
        for _, row in holdings.iterrows()
    )
    report = f"""# 量化投资基线报告

> 本报告仅用于比赛流水线验证，不构成投资建议。

## 数据

- 数据区间：{quality['date_min']} 至 {quality['date_max']}
- 标准化记录：{quality['output_rows']:,}
- 官方股票池覆盖：{quality['covered_stocks']} / {quality['official_pool_size']}
- 重复记录移除：{quality['duplicate_rows_removed']}
- 异常行情记录移除：{quality['invalid_market_rows_removed']}

## 因子

- 因子版本：{factor_summary['factor_version']}
- 形成日：{factor_summary['formation_date']}
- 有效权重：{json.dumps(factor_summary['effective_weights'], ensure_ascii=False)}
- 不可用因子组：{', '.join(factor_summary['unavailable_groups']) or '无'}
- 说明：{factor_summary['fundamental_note']}

## 组合

- 权重方法：{explanation['weight_method']}
- 选股分数：{score_column}
- 投资比例：{explanation['invested_weight']:.2%}
- 现金比例：{explanation['cash_weight']:.2%}

| 代码 | 名称 | 板块 | 权重 | 选股得分 |
|---|---|---|---:|---:|
{holding_rows}

## 样本外回测

- 测试区间：{metrics['test_start']} 至 {metrics['test_end']}（{metrics['test_days']} 个交易日）
- 计价口径：评测首日实际开盘价买入，末日常规交易收盘价卖出，期间不调仓
- 组合收益：{_pct(metrics['portfolio']['total_return'])}
- 基准收益：{_pct(metrics['benchmark']['total_return'])}
- 组合年化波动率：{_pct(metrics['portfolio']['annualized_volatility'])}
- 组合最大回撤：{_pct(metrics['portfolio']['max_drawdown'])}
- Sharpe proxy：{metrics['portfolio']['sharpe_proxy']:.3f}

## 风险说明

组合按形成日确定初始权重，在评测首日开盘一次买入，测试窗口内不调仓，并在
末日收盘计价。因子引擎为
`factor_skill.py` 的 PIT 六板块版本；基本面缺失不会被伪造，基准来源为
{metrics['benchmark_source']}。
"""
    (output / "investment_report.md").write_text(report, encoding="utf-8")


def write_live_report(
    output: Path,
    quality: dict,
    factor_summary: dict,
    portfolio: pd.DataFrame,
    explanation: dict,
) -> None:
    holdings = portfolio[portfolio["code"] != "CASH"]
    score_column = explanation["selection_score"]
    rows = "\n".join(
        f"| {row.code} | {row['name']} | {row.sector} | {row.weight:.2%} | "
        f"{row[score_column]:.4f} |"
        for _, row in holdings.iterrows()
    )
    report = f"""# 正式比赛组合报告

- 运行模式：live（不读取也不要求未来20日收益）
- 数据截止日：{quality['date_max']}
- 因子形成日：{factor_summary['formation_date']}
- 因子版本：{factor_summary['factor_version']}
- 选股分数：{score_column}
- 权重方法：{explanation['weight_method']}
- 股票仓位：{explanation['invested_weight']:.2%}
- 现金仓位：{explanation['cash_weight']:.2%}

| 代码 | 名称 | 板块 | 权重 | 选股分数 |
|---|---|---|---:|---:|
{rows}

正式投资组合结果为 `Portfolio.json`，格式与组委会提交样例一致。现金不作为证券代码写入，
股票权重不足100%的部分表示现金仓位。`competition_portfolio.csv` 仅作为兼容/审计文件保留。
"""
    (output / "competition_report.md").write_text(report, encoding="utf-8")


def write_competition_portfolio(
    output: Path,
    portfolio: pd.DataFrame,
    official_codes: set[str],
    tradable_codes: set[str],
) -> dict:
    holdings = portfolio.loc[
        portfolio["code"].ne("CASH"), ["code", "weight"]
    ].copy()
    holdings["code"] = holdings["code"].astype("string").str.zfill(6)
    holdings["weight"] = pd.to_numeric(holdings["weight"], errors="coerce")
    all_cash = holdings.empty
    checks = {
        "nonempty_or_all_cash": (not holdings.empty) or all_cash,
        "codes_are_six_digits": bool(
            holdings["code"].str.fullmatch(r"\d{6}").all()
        ),
        "codes_in_official_pool": set(holdings["code"]).issubset(official_codes),
        "codes_tradable_on_formation_date": set(
            holdings["code"]
        ).issubset(tradable_codes),
        "unique_codes": not holdings["code"].duplicated().any(),
        "finite_nonnegative_weights": bool(
            holdings["weight"].notna().all()
            and (holdings["weight"] >= 0).all()
        ),
        "stock_weight_not_above_one": bool(
            holdings["weight"].sum() <= 1.0 + 1e-10
        ),
    }
    if not all(checks.values()):
        raise ValueError(f"competition portfolio validation failed: {checks}")
    # Backward-compatible CSV plus the official sample-compatible Portfolio.json.
    holdings.to_csv(
        output / "competition_portfolio.csv",
        index=False,
        encoding="utf-8-sig",
        float_format="%.8f",
    )
    portfolio_map = {
        str(row.code).zfill(6): round(float(row.weight), 8)
        for row in holdings.itertuples(index=False)
    }
    # The organizer requires every official stock to be explicit when the
    # agent reaches an all-cash decision.
    all_cash = not portfolio_map
    if all_cash:
        portfolio_map = {str(code).zfill(6): 0.0 for code in sorted(official_codes)}
    (output / "Portfolio.json").write_text(
        json.dumps(portfolio_map, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    audit = {
        "passed": True,
        "checks": checks,
        "selected_stocks": int(len(holdings)),
        "stock_weight": float(holdings["weight"].sum()),
        "cash_weight": float(max(0.0, 1.0 - holdings["weight"].sum())),
        "cash_representation": "all official codes are written as 0.0 for an all-cash decision; otherwise CASH is implicit",
        "all_cash": all_cash,
    }
    (output / "competition_portfolio_validation.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return audit


def _resolve_dates(
    dates: list,
    *,
    mode: str,
    test_days: int,
    requested_formation_date: str | None,
) -> tuple[pd.Timestamp, pd.DatetimeIndex]:
    calendar = pd.DatetimeIndex(pd.to_datetime(dates)).drop_duplicates().sort_values()
    if requested_formation_date:
        formation_date = pd.Timestamp(requested_formation_date).normalize()
        if formation_date not in calendar:
            raise ValueError(
                f"formation date {formation_date.date()} is not present in price data"
            )
    elif mode == "live":
        formation_date = pd.Timestamp(calendar[-1])
    else:
        if len(calendar) <= test_days:
            raise ValueError("insufficient dates for the requested backtest window")
        formation_date = pd.Timestamp(calendar[-test_days - 1])

    history_dates = calendar[calendar <= formation_date]
    if len(history_dates) <= 120:
        raise ValueError("insufficient history for 120-day factors")
    if mode == "live":
        return formation_date, pd.DatetimeIndex([])

    future_dates = calendar[calendar > formation_date]
    if len(future_dates) < test_days:
        raise ValueError(
            f"backtest requires {test_days} future trading dates after formation date"
        )
    return formation_date, future_dates[:test_days]


def _load_sector_map(path: Path | None) -> dict[str, str] | None:
    if path is None:
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("--sector-config must contain a JSON object")
    return payload


def _factor_price_quality(
    data: pd.DataFrame,
    factor_data_dir: Path,
    normalized_input_audit: dict,
) -> dict:
    return {
        "source": str((factor_data_dir / "TRD_Dalyr.csv").resolve()),
        "source_role": "factor_and_backtest_price_truth",
        "source_rows": len(data),
        "output_rows": len(data),
        "date_min": data["date"].min().date().isoformat(),
        "date_max": data["date"].max().date().isoformat(),
        "official_pool_size": 49,
        "covered_stocks": int(data["code"].nunique()),
        "missing_official_codes": [],
        "excluded_non_pool_rows": 0,
        "duplicate_rows_removed": 0,
        "invalid_date_rows_removed": 0,
        "invalid_market_rows_removed": 0,
        "missing_values": {
            column: int(count) for column, count in data.isna().sum().items()
        },
        "checks": {
            "unique_code_date": not data.duplicated(["code", "date"]).any(),
            "valid_ohlc": bool(
                (
                    (
                        data["high"]
                        >= data[["open", "close", "low"]].max(axis=1)
                    )
                    & (
                        data["low"]
                        <= data[["open", "close", "high"]].min(axis=1)
                    )
                ).all()
            ),
            "nonnegative_activity": bool(
                ((data["volume"] >= 0) & (data["amount"] >= 0)).all()
            ),
            "full_official_pool": bool(data["code"].nunique() == 49),
        },
        "normalized_input_audit": normalized_input_audit,
    }


def _audit_price_source_consistency(
    normalized: pd.DataFrame,
    factor_prices: pd.DataFrame,
) -> dict:
    """Require the handoff price file to agree with canonical factor OHLCV."""
    keys = ["date", "code"]
    fields = ["open", "high", "low", "close", "volume", "amount"]
    comparison = normalized[keys + fields].merge(
        factor_prices[keys + fields],
        on=keys,
        how="left",
        suffixes=("_input", "_factor"),
        indicator=True,
        validate="one_to_one",
    )
    missing_keys = comparison["_merge"].ne("both")
    field_mismatches = {}
    for field in fields:
        left = pd.to_numeric(
            comparison[f"{field}_input"], errors="coerce"
        )
        right = pd.to_numeric(
            comparison[f"{field}_factor"], errors="coerce"
        )
        tolerance = 1e-8 * np.maximum(1.0, right.abs())
        mismatch = (left.isna() ^ right.isna()) | (
            left.notna() & right.notna() & ((left - right).abs() > tolerance)
        )
        field_mismatches[field] = int(mismatch.sum())
    passed = not missing_keys.any() and not any(field_mismatches.values())
    return {
        "passed": bool(passed),
        "rule": (
            "every normalized input code-date must exist in TRD_Dalyr.csv and "
            "open/high/low/close/volume/amount must match"
        ),
        "normalized_rows": int(len(normalized)),
        "matched_rows": int(comparison["_merge"].eq("both").sum()),
        "missing_code_date_rows": int(missing_keys.sum()),
        "field_mismatch_counts": field_mismatches,
    }


def _load_investment_evidence(
    output: Path,
    factor_version: str | None,
) -> dict:
    path = output / "rolling_alpha_validation.json"
    if not path.exists():
        return {
            "investment_evidence_status": "not_available",
            "investment_evidence_passed": False,
            "artifact": path.name,
            "note": "run the offline rolling Alpha validation to create evidence",
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("factor_version") != factor_version:
        return {
            "investment_evidence_status": "stale_version",
            "investment_evidence_passed": False,
            "artifact": path.name,
            "evidence_factor_version": payload.get("factor_version"),
            "current_factor_version": factor_version,
        }
    status = payload.get("validation_status", {})
    return {
        **status,
        "artifact": path.name,
    }


def _remove_mode_incompatible_artifacts(output: Path, mode: str) -> None:
    """Keep one output directory from mixing live and backtest deliverables."""
    incompatible = (
        {
            "backtest_daily.csv",
            "backtest_metrics.json",
            "investment_report.md",
        }
        if mode == "live"
        else {
            "competition_portfolio.csv",
            "Portfolio.json",
            "competition_portfolio_validation.json",
            "competition_report.md",
        }
    )
    for name in incompatible:
        path = output / name
        if path.is_file():
            path.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Normalized stock_daily.csv audited by data_skill.",
    )
    parser.add_argument(
        "--factor-data-dir",
        type=Path,
        required=True,
        help=(
            "Directory containing TRD_Co.csv, TRD_Cptl.csv, TRD_Dalyr.csv, "
            "TRD_Index.csv and the other factor CSV files."
        ),
    )
    parser.add_argument("--output", type=Path, default=Path("output/baseline-run"))
    parser.add_argument(
        "--mode",
        choices=["backtest", "live"],
        default="backtest",
        help=(
            "backtest withholds the next test-days; live scores the latest "
            "available date and does not require future prices"
        ),
    )
    parser.add_argument(
        "--formation-date",
        help="Optional explicit formation date present in the price calendar.",
    )
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--test-days", type=int, default=20)
    parser.add_argument("--top-n", type=int, default=4)
    parser.add_argument(
        "--weight-method",
        choices=["equal", "score", "risk_adjusted"],
        default="risk_adjusted",
    )
    parser.add_argument("--max-weight", type=float, default=0.12)
    parser.add_argument("--max-sector-weight", type=float, default=0.24)
    parser.add_argument("--gross-exposure", type=float, default=1.0)
    parser.add_argument(
        "--selection-score",
        choices=["alpha_score_20d", "composite_score"],
        default="alpha_score_20d",
    )
    parser.add_argument("--benchmark-code", default="000300")
    parser.add_argument(
        "--benchmark-fallback",
        choices=["error", "pool_loo"],
        default="error",
    )
    parser.add_argument(
        "--sector-config",
        type=Path,
        help="Optional JSON object mapping six-digit stock codes to sector names.",
    )
    parser.add_argument(
        "--token-usage-file",
        type=Path,
        help=("JiuwenSwarm request usage JSON containing input/output/total token counts. "
              "Alternatively set JIUWENSWARM_TOKEN_USAGE_JSON or JIUWENSWARM_TOKEN_USAGE_FILE."),
    )
    parser.add_argument("--resource-sample-interval", type=float, default=0.25)
    args = parser.parse_args()

    if args.test_days < 1:
        parser.error("--test-days must be positive")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    _remove_mode_incompatible_artifacts(output, args.mode)
    factor_data_dir = args.factor_data_dir.resolve()
    sector_map = _load_sector_map(args.sector_config)
    logger = StageLogger(
        token_usage_path=args.token_usage_file,
        sample_interval=args.resource_sample_interval,
    )

    try:
        with logger.stage("data_skill") as stage:
            normalized_data, input_quality = run_data_skill(
                args.input.resolve(),
                output,
                args.start_date,
                args.end_date,
            )
            normalized_input_audit = {
                "source": input_quality["source"],
                "source_sha256": input_quality["source_sha256"],
                "output_rows": input_quality["output_rows"],
                "covered_stocks": input_quality["covered_stocks"],
                "missing_official_codes": input_quality["missing_official_codes"],
                "excluded_non_pool_rows": input_quality["excluded_non_pool_rows"],
                "note": (
                    "Audited for interface compatibility. Factor and backtest "
                    "prices use TRD_Dalyr.csv as the shared source of truth."
                ),
            }
            data = load_workflow_price_data(
                factor_data_dir,
                sector_map=sector_map,
            )
            if args.start_date:
                data = data[data["date"] >= pd.Timestamp(args.start_date)].copy()
            if args.end_date:
                data = data[data["date"] <= pd.Timestamp(args.end_date)].copy()
            data = data.sort_values(["date", "code"]).reset_index(drop=True)
            price_source_consistency = _audit_price_source_consistency(
                normalized_data,
                data,
            )
            if not price_source_consistency["passed"]:
                raise ValueError(
                    "normalized input and canonical factor prices disagree: "
                    f"{price_source_consistency}"
                )
            quality = _factor_price_quality(
                data,
                factor_data_dir,
                normalized_input_audit,
            )
            quality["price_source_consistency"] = price_source_consistency
            data.to_parquet(output / "price_data.parquet", index=False)
            (output / "data_quality_report.json").write_text(
                json.dumps(quality, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            stage["rows"] = len(data)
            stage["artifacts"] = [
                "price_data.parquet",
                "data_quality_report.json",
            ]

        dates = sorted(pd.Series(data["date"].unique()).tolist())
        formation_date, evaluation_dates = _resolve_dates(
            dates,
            mode=args.mode,
            test_days=args.test_days,
            requested_formation_date=args.formation_date,
        )

        with logger.stage("factor_skill") as stage:
            scores, factor_summary = run_factor_skill(
                factor_data_dir,
                formation_date,
                output,
                benchmark_code=args.benchmark_code,
                benchmark_fallback=args.benchmark_fallback,
                sector_map=sector_map,
            )
            investment_evidence = _load_investment_evidence(
                output,
                factor_summary.get("factor_version"),
            )
            factor_summary["validation_status"][
                "investment_evidence_status"
            ] = investment_evidence.get(
                "investment_evidence_status", "not_available"
            )
            factor_summary["validation_status"][
                "investment_evidence_passed"
            ] = bool(
                investment_evidence.get("investment_evidence_passed", False)
            )
            factor_summary["validation_status"][
                "investment_evidence_artifact"
            ] = investment_evidence["artifact"]
            (output / "factor_summary_new.json").write_text(
                json.dumps(
                    factor_summary,
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                ),
                encoding="utf-8",
            )
            if args.mode == "live":
                unavailable = scores.loc[
                    scores["unexplained_formation_price_missing"].fillna(True),
                    [
                        "code",
                        "latest_price_date",
                        "current_suspension_flag",
                    ],
                ]
                if not unavailable.empty:
                    stale = unavailable.assign(
                        latest_price_date=unavailable[
                            "latest_price_date"
                        ].dt.date.astype("string")
                    ).to_dict("records")
                    raise ValueError(
                        "live mode found formation-date price gaps that are "
                        "not explained by a known active suspension; "
                        f"unexplained={stale}"
                    )
            benchmark_returns = None
            if (
                args.mode == "backtest"
                and not factor_summary["benchmark_fallback_used"]
            ):
                benchmark_returns = load_benchmark_returns(
                    factor_data_dir,
                    args.benchmark_code,
                )
            stage["rows"] = len(scores)
            stage["artifacts"] = [
                "factor_scores_new.parquet",
                "factor_summary_new.json",
                "factor_lineage_new.json",
                "factor_coverage_new.csv",
                "factor_validation_new.json",
            ]

        with logger.stage("portfolio_skill") as stage:
            portfolio, explanation = run_portfolio_skill(
                scores,
                output,
                top_n=args.top_n,
                method=args.weight_method,
                max_weight=args.max_weight,
                max_sector_weight=args.max_sector_weight,
                gross_exposure=args.gross_exposure,
                selection_score=args.selection_score,
            )
            stage["rows"] = len(portfolio)
            stage["artifacts"] = [
                "portfolio_result.csv",
                "portfolio_explanation.json",
            ]

        metrics = None
        competition_audit = None
        if args.mode == "backtest":
            with logger.stage("backtest") as stage:
                backtest_data = data[data["date"] <= evaluation_dates[-1]].copy()
                daily, metrics = run_backtest(
                    backtest_data,
                    portfolio,
                    formation_date,
                    output,
                    benchmark_returns=benchmark_returns,
                    benchmark_code=factor_summary.get("benchmark_code"),
                    allow_pool_benchmark=bool(
                        factor_summary.get("benchmark_fallback_used")
                    ),
                )
                if len(daily) != args.test_days:
                    raise ValueError(
                        "backtest output does not match the requested trading-day count"
                    )
                stage["rows"] = len(daily)
                stage["artifacts"] = [
                    "backtest_daily.csv",
                    "backtest_metrics.json",
                ]
        else:
            with logger.stage("competition_output") as stage:
                competition_audit = write_competition_portfolio(
                    output,
                    portfolio,
                    set(scores["code"].astype("string")),
                    set(
                        scores.loc[
                            scores["tradable_on_formation_date"].fillna(False),
                            "code",
                        ].astype("string")
                    ),
                )
                stage["rows"] = competition_audit["selected_stocks"]
                stage["artifacts"] = [
                    "competition_portfolio.csv",
                    "Portfolio.json",
                    "competition_portfolio_validation.json",
                ]

        with logger.stage("report") as stage:
            if args.mode == "backtest":
                write_report(
                    output,
                    quality,
                    factor_summary,
                    portfolio,
                    explanation,
                    metrics,
                )
                stage["artifacts"] = ["investment_report.md"]
            else:
                write_live_report(
                    output,
                    quality,
                    factor_summary,
                    portfolio,
                    explanation,
                )
                stage["artifacts"] = ["competition_report.md"]

        logger.write(output)
        deliverables = sorted(
            path.name for path in output.iterdir() if path.is_file()
        )
        if args.mode == "live":
            deliverables = [
                name
                for name in deliverables
                if name
                not in {
                    "backtest_daily.csv",
                    "backtest_metrics.json",
                    "investment_report.md",
                }
            ]
        else:
            deliverables = [
                name
                for name in deliverables
                if name
                not in {
                    "competition_portfolio.csv",
                    "Portfolio.json",
                    "competition_portfolio_validation.json",
                    "competition_report.md",
                }
            ]
        summary = {
            "status": "completed",
            "mode": args.mode,
            "input": str(args.input.resolve()),
            "price_source": quality["source"],
            "factor_engine": "factor_skill.py",
            "factor_version": factor_summary.get("factor_version"),
            "formation_date": formation_date.date().isoformat(),
            "selection_score": args.selection_score,
            "benchmark_code": (
                metrics.get("benchmark_code")
                if metrics
                else factor_summary.get("benchmark_code")
            ),
            "benchmark_source": (
                metrics.get("benchmark_source") if metrics else None
            ),
            "test_start": metrics["test_start"] if metrics else None,
            "test_end": metrics["test_end"] if metrics else None,
            "test_days": metrics["test_days"] if metrics else None,
            "selected_stocks": int((portfolio["code"] != "CASH").sum()),
            "active_suspension_count": int(
                scores["current_suspension_flag"].fillna(False).sum()
            ),
            "tradable_stock_count": int(
                scores["tradable_on_formation_date"].fillna(False).sum()
            ),
            "stock_weight": float(
                portfolio.loc[portfolio["code"] != "CASH", "weight"].sum()
            ),
            "cash_weight": float(
                portfolio.loc[portfolio["code"] == "CASH", "weight"].sum()
            ),
            "portfolio_total_return": (
                metrics["portfolio"]["total_return"] if metrics else None
            ),
            "portfolio_max_drawdown": (
                metrics["portfolio"]["max_drawdown"] if metrics else None
            ),
            "competition_portfolio_validation": competition_audit,
            "validation_status": factor_summary.get("validation_status", {}),
            "investment_evidence": investment_evidence,
            "deliverables": sorted(
                set(deliverables + ["run_summary.json"])
            ),
        }
        (output / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        artifact_manifest = {
            "schema_version": "1.0",
            "resource_log": str((output / "resource_log.json").relative_to(output.parent)),
            "workflow_log": str((output / "workflow_log.json").relative_to(output.parent)),
            "reports": [
                str(
                    (output / "final" / "report" / "quantitative_investment_report.md").relative_to(
                        output.parent
                    )
                )
            ],
        }
        (output.parent / ".jiuwenswarm-artifacts.json").write_text(
            json.dumps(artifact_manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # Final presentation layer: consolidate existing results without
        # changing any data, factor, portfolio or backtest decision.
        final_output = build_final_outputs(output, mode=args.mode)
        summary["final_output"] = final_output
        summary["deliverables"] = sorted(
            set(summary["deliverables"] + [
                "final/final_summary.json",
                "final/report/quantitative_investment_report.md",
                "final/portfolio/portfolio_detail.csv",
            ])
        )
        (output / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        holdings = portfolio[portfolio["code"] != "CASH"]
        print("=" * 60)
        print("OpenJiuwen Quantitative Investment Workflow")
        print("=" * 60)
        print(
            f"[OK] mode={args.mode} | formation={formation_date.date().isoformat()} "
            f"| universe={factor_summary.get('stock_count', len(scores))} "
            f"| selected={len(holdings)}"
        )
        print(
            f"[PORTFOLIO] equity={holdings['weight'].sum():.2%} "
            f"| cash={portfolio.loc[portfolio['code'] == 'CASH', 'weight'].sum():.2%}"
        )
        print("[FINAL HOLDINGS]")
        for _, row in holdings.sort_values("weight", ascending=False).iterrows():
            print(
                f"  {str(row['code']).zfill(6)}  {row['name']}  "
                f"{row['sector']}  {row['weight']:.2%}"
            )
        print(f"[REPORT] {final_output['report']}")
        if final_output.get("portfolio_json"):
            print(f"[SUBMISSION] {final_output['portfolio_json']}")
        print(f"[SUMMARY] {final_output['final_summary']}")
        print("=" * 60)
    except Exception:
        logger.write(output)
        raise


if __name__ == "__main__":
    main()
