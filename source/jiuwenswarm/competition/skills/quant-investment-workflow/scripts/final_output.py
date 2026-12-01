"""Final competition-facing output packager.

This module does not change data, factor, selection, weighting, or backtest logic.
It only consolidates artifacts already produced by the workflow into a concise
final/ directory and renders a human-readable quantitative investment report.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _pct(value: Any, digits: int = 2) -> str:
    try:
        if value is None or not np.isfinite(float(value)):
            return "N/A"
        return f"{float(value):.{digits}%}"
    except (TypeError, ValueError):
        return "N/A"


def _num(value: Any, digits: int = 3) -> str:
    try:
        if value is None or not np.isfinite(float(value)):
            return "N/A"
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "N/A"


def _value_with_unit(value: Any, unit: str, digits: int = 2) -> str:
    rendered = _num(value, digits)
    return rendered if rendered == "N/A" else f"{rendered} {unit}"


def _copy_if_exists(source: Path, target: Path) -> bool:
    if not source.exists() or not source.is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return True


def _risk_level(volatility: float, quantiles: tuple[float, float, float]) -> str:
    q25, q50, q75 = quantiles
    if not np.isfinite(volatility):
        return "未知"
    if volatility <= q25:
        return "较低"
    if volatility <= q50:
        return "中低"
    if volatility <= q75:
        return "中高"
    return "较高"


def _stock_reason(row: pd.Series, selected_count: int, vol_quantiles: tuple[float, float, float]) -> list[str]:
    reasons: list[str] = []
    alpha_rank = pd.to_numeric(pd.Series([row.get("alpha_rank_20d")]), errors="coerce").iloc[0]
    alpha = pd.to_numeric(pd.Series([row.get("alpha_score_20d")]), errors="coerce").iloc[0]
    composite_rank = pd.to_numeric(pd.Series([row.get("rank")]), errors="coerce").iloc[0]
    risk_score = pd.to_numeric(pd.Series([row.get("risk_control_score")]), errors="coerce").iloc[0]
    volatility = pd.to_numeric(pd.Series([row.get("volatility_60")]), errors="coerce").iloc[0]

    if pd.notna(alpha_rank):
        reasons.append(f"20日 Alpha 排名第 {int(alpha_rank)}，Alpha 得分为 {_num(alpha, 3)}。")
    elif pd.notna(alpha):
        reasons.append(f"20日 Alpha 得分为 {_num(alpha, 3)}，进入最终候选组合。")
    if pd.notna(composite_rank):
        reasons.append(f"综合因子排名第 {int(composite_rank)}，提供跨因子维度的辅助确认。")
    if pd.notna(risk_score):
        if risk_score >= 0.30:
            reasons.append(f"风险控制得分 {_num(risk_score, 3)}，在入选标的中表现相对稳健。")
        elif risk_score < 0:
            reasons.append(f"风险控制得分 {_num(risk_score, 3)} 偏弱，仓位需结合波动和组合约束审慎控制。")
        else:
            reasons.append(f"风险控制得分 {_num(risk_score, 3)}，处于中性区间。")
    if pd.notna(volatility):
        reasons.append(
            f"60日年化波动率约 {_pct(volatility)}，在本次入选组合中属于{_risk_level(float(volatility), vol_quantiles)}风险水平。"
        )
    if not reasons:
        reasons.append(f"该标的依据当前选股分数进入前 {selected_count} 名候选，并通过组合约束。")
    return reasons


def _selected_stock_records(portfolio: pd.DataFrame) -> list[dict[str, Any]]:
    holdings = portfolio.loc[portfolio["code"].astype(str).ne("CASH")].copy()
    if holdings.empty:
        return []
    vols = pd.to_numeric(holdings.get("volatility_60"), errors="coerce")
    valid_vols = vols.dropna()
    if valid_vols.empty:
        quantiles = (np.nan, np.nan, np.nan)
    else:
        q = valid_vols.quantile([0.25, 0.50, 0.75])
        quantiles = (float(q.loc[0.25]), float(q.loc[0.50]), float(q.loc[0.75]))

    records: list[dict[str, Any]] = []
    for _, row in holdings.sort_values("weight", ascending=False).iterrows():
        record = {
            "code": str(row.get("code", "")).zfill(6),
            "name": str(row.get("name", "")),
            "sector": str(row.get("sector", "")),
            "weight": float(row.get("weight", 0.0)),
            "alpha_score_20d": None if pd.isna(row.get("alpha_score_20d")) else float(row.get("alpha_score_20d")),
            "alpha_rank_20d": None if pd.isna(row.get("alpha_rank_20d")) else int(row.get("alpha_rank_20d")),
            "composite_score": None if pd.isna(row.get("composite_score")) else float(row.get("composite_score")),
            "risk_control_score": None if pd.isna(row.get("risk_control_score")) else float(row.get("risk_control_score")),
            "volatility_60": None if pd.isna(row.get("volatility_60")) else float(row.get("volatility_60")),
            "reasons": _stock_reason(row, len(holdings), quantiles),
        }
        records.append(record)
    return records


def _factor_methodology(factor_summary: dict[str, Any]) -> list[tuple[str, str]]:
    weights = factor_summary.get("configured_group_weights") or {}
    preferred = [
        ("valuation", "估值"),
        ("profitability_quality", "盈利与质量"),
        ("growth", "成长"),
        ("shareholder_return", "股东回报"),
        ("technical", "技术与趋势"),
        ("sentiment", "分析师与情绪"),
        ("risk_liquidity", "风险与流动性"),
    ]
    available: set[str] = set()
    for sector_weights in weights.values():
        if isinstance(sector_weights, dict):
            available.update(sector_weights)
    return [(key, label) for key, label in preferred if key in available]


def _make_summary(
    *,
    mode: str,
    quality: dict[str, Any],
    factor_summary: dict[str, Any],
    explanation: dict[str, Any],
    portfolio: pd.DataFrame,
    metrics: dict[str, Any],
    rolling: dict[str, Any],
    resource: dict[str, Any],
    run_summary: dict[str, Any],
) -> dict[str, Any]:
    selected = _selected_stock_records(portfolio)
    sector_weights = {
        str(k): float(v) for k, v in (explanation.get("sector_weights") or {}).items()
    }
    market = factor_summary.get("market_context") or {}
    validation = factor_summary.get("validation_status") or {}
    rolling_validation = rolling.get("validation_status") or {}
    alpha_signal = (rolling.get("signal_summary") or {}).get("alpha_score_20d") or {}

    return {
        "schema_version": "final-summary-v1",
        "mode": mode,
        "formation_date": factor_summary.get("formation_date") or run_summary.get("formation_date"),
        "data": {
            "date_min": quality.get("date_min"),
            "date_max": quality.get("date_max"),
            "official_pool_size": quality.get("official_pool_size"),
            "covered_stocks": quality.get("covered_stocks"),
            "output_rows": quality.get("output_rows"),
        },
        "factor": {
            "factor_version": factor_summary.get("factor_version"),
            "selection_score": explanation.get("selection_score") or run_summary.get("selection_score"),
            "stock_count": factor_summary.get("stock_count"),
            "sector_count": factor_summary.get("sector_count"),
            "sector_counts": factor_summary.get("sector_counts") or {},
            "available_factor_count": len(factor_summary.get("available_factors") or []),
            "unavailable_groups": factor_summary.get("unavailable_groups") or [],
            "engineering_validation_passed": validation.get("engineering_validation_passed"),
        },
        "market_context": market,
        "portfolio": {
            "weight_method": explanation.get("weight_method"),
            "constraints": explanation.get("constraints") or {},
            "selected_stocks": len(selected),
            "stock_weight": float(explanation.get("invested_weight") or 0.0),
            "cash_weight": float(explanation.get("cash_weight") or 0.0),
            "sector_weights": sector_weights,
            "holdings": selected,
        },
        "backtest": metrics or None,
        "rolling_validation": {
            "available": bool(rolling),
            "formation_period_count": rolling.get("formation_period_count"),
            "observation_count": rolling.get("observation_count"),
            "investment_evidence_status": rolling_validation.get("investment_evidence_status"),
            "investment_evidence_passed": rolling_validation.get("investment_evidence_passed"),
            "alpha_rank_ic_mean": alpha_signal.get("rank_ic_mean"),
            "alpha_positive_rank_ic_ratio": alpha_signal.get("positive_rank_ic_ratio"),
            "alpha_top_bottom_return_mean": alpha_signal.get("top_bottom_return_mean"),
            "alpha_statistically_positive_95": alpha_signal.get("statistically_positive_95"),
        },
        "resources": {
            "elapsed_seconds": (resource.get("end_to_end") or {}).get("elapsed_seconds"),
            "tokens": resource.get("tokens") or {},
            "peaks": resource.get("peaks") or {},
        },
    }


def _report_markdown(summary: dict[str, Any], factor_summary: dict[str, Any]) -> str:
    data = summary["data"]
    factor = summary["factor"]
    market = summary.get("market_context") or {}
    portfolio = summary["portfolio"]
    backtest = summary.get("backtest")
    rolling = summary.get("rolling_validation") or {}
    resources = summary.get("resources") or {}
    holdings = portfolio.get("holdings") or []

    holding_rows = []
    for item in holdings:
        holding_rows.append(
            f"| {item['code']} | {item['name']} | {item['sector']} | {_pct(item['weight'])} | "
            f"{_num(item.get('alpha_score_20d'))} | {_num(item.get('risk_control_score'))} | {_pct(item.get('volatility_60'))} |"
        )
    holding_table = "\n".join(holding_rows) or "| - | - | - | - | - | - | - |"

    sector_rows = "\n".join(
        f"| {sector} | {_pct(weight)} |"
        for sector, weight in sorted(
            (portfolio.get("sector_weights") or {}).items(),
            key=lambda item: item[1],
            reverse=True,
        )
    ) or "| - | - |"

    factor_rows = []
    effective = factor_summary.get("configured_group_weights") or {}
    for key, label in _factor_methodology(factor_summary):
        values = [
            float(mapping[key])
            for mapping in effective.values()
            if isinstance(mapping, dict) and key in mapping
        ]
        range_text = (
            f"{min(values):.0%}–{max(values):.0%}" if values else "按板块配置"
        )
        factor_rows.append(f"| {label} | {range_text} |")
    factor_table = "\n".join(factor_rows) or "| 多因子综合 | 按现有因子引擎配置 |"

    stock_sections: list[str] = []
    for idx, item in enumerate(holdings, start=1):
        bullets = "\n".join(f"- {reason}" for reason in item.get("reasons", []))
        stock_sections.append(
            f"### {idx}. {item['name']}（{item['code']}）\n\n"
            f"- 所属板块：{item['sector']}\n"
            f"- 最终持仓：{_pct(item['weight'])}\n"
            f"- Alpha 得分：{_num(item.get('alpha_score_20d'))}\n"
            f"- 风险控制得分：{_num(item.get('risk_control_score'))}\n"
            f"- 60日年化波动率：{_pct(item.get('volatility_60'))}\n\n"
            f"**入选解释**\n\n{bullets}\n"
        )
    stock_text = "\n\n".join(stock_sections)

    market_regime_map = {
        "risk_on": "风险偏好较高",
        "neutral": "中性",
        "risk_off": "风险偏好较低",
    }
    regime = market.get("market_regime")
    regime_cn = market_regime_map.get(str(regime), str(regime or "未知"))

    if backtest:
        p = backtest.get("portfolio") or {}
        b = backtest.get("benchmark") or {}
        backtest_section = f"""## 8. 样本外回测结果

本次回测形成日为 **{backtest.get('formation_date', 'N/A')}**，测试区间为 **{backtest.get('test_start', 'N/A')} 至 {backtest.get('test_end', 'N/A')}**，共 {backtest.get('test_days', 'N/A')} 个交易日。组合在测试首日开盘建立固定仓位，期间不调仓，并在末日收盘计价。

| 指标 | 投资组合 | 基准 |
|---|---:|---:|
| 区间累计收益率 | {_pct(p.get('total_return'))} | {_pct(b.get('total_return'))} |
| 年化收益率 | {_pct(p.get('annualized_return'))} | {_pct(b.get('annualized_return'))} |
| 年化波动率 | {_pct(p.get('annualized_volatility'))} | {_pct(b.get('annualized_volatility'))} |
| 最大回撤 | {_pct(p.get('max_drawdown'))} | {_pct(b.get('max_drawdown'))} |
| Sharpe proxy | {_num(p.get('sharpe_proxy'))} | {_num(b.get('sharpe_proxy'))} |

> 回测用于历史样本外验证，不构成对未来收益的承诺。
"""
    else:
        backtest_section = """## 8. 当前组合与历史验证说明

当前运行模式为 **live**。本次形成最终组合时不读取形成日之后的未来收益，也不使用未来20日标签参与选股或仓位决策。历史预测能力仅通过独立的滚动验证结果进行研究性说明。
"""

    rolling_section = ""
    if rolling.get("available"):
        evidence_status = rolling.get("investment_evidence_status") or "未标记"
        rolling_section = f"""
### 8.1 滚动 Alpha 验证

- 历史形成期数量：{rolling.get('formation_period_count') or 'N/A'}
- 有效观测数量：{rolling.get('observation_count') or 'N/A'}
- Alpha 平均 Rank IC：{_num(rolling.get('alpha_rank_ic_mean'), 4)}
- Rank IC 为正比例：{_pct(rolling.get('alpha_positive_rank_ic_ratio'))}
- 顶底组合平均收益差：{_pct(rolling.get('alpha_top_bottom_return_mean'))}
- 95% 统计显著性：{'通过' if rolling.get('alpha_statistically_positive_95') else '未通过'}
- 投资证据状态：{evidence_status}

上述结果用于刻画历史稳定性。工程/PIT 校验通过与预测能力统计显著并不是同一个概念，报告不将两者混为一谈。
"""

    token_info = resources.get("tokens") or {}
    peak = resources.get("peaks") or {}
    report = f"""# 基于 openJiuwen 的量化投资分析报告

> **用途说明**：本报告由现有量化投资工作流的确定性结果自动汇总生成，用于比赛作品展示与复现；不构成任何现实投资建议。

## 1. 投资结论摘要

本次策略在组委会指定股票池内进行多因子横截面评分，在形成日 **{summary.get('formation_date', 'N/A')}** 基于现有 PIT 因子引擎生成投资组合。当前市场状态判断为 **{regime_cn}**，最终选择 **{portfolio.get('selected_stocks', 0)}** 只股票，股票仓位 **{_pct(portfolio.get('stock_weight'))}**，现金仓位 **{_pct(portfolio.get('cash_weight'))}**。

### 最终投资组合

| 代码 | 名称 | 板块 | 持仓 | Alpha得分 | 风险控制得分 | 60日波动率 |
|---|---|---|---:|---:|---:|---:|
{holding_table}

### 组合概览

- 权重方法：`{portfolio.get('weight_method') or 'N/A'}`
- 选股分数：`{factor.get('selection_score') or 'N/A'}`
- 因子版本：`{factor.get('factor_version') or 'N/A'}`
- 工程/PIT 校验：{'通过' if factor.get('engineering_validation_passed') else '未确认'}
- 市场20日动量：{_pct(market.get('benchmark_momentum_20'))}
- 市场60日动量：{_pct(market.get('benchmark_momentum_60'))}
- 市场20日年化波动率：{_pct(market.get('benchmark_volatility_20'))}
- 市场120日回撤：{_pct(market.get('benchmark_drawdown_120'))}

## 2. 数据与投资范围

- 数据区间：**{data.get('date_min') or 'N/A'} 至 {data.get('date_max') or 'N/A'}**
- 官方股票池：**{data.get('official_pool_size') or 'N/A'}** 只
- 实际覆盖：**{data.get('covered_stocks') or 'N/A'}** 只
- 行情标准化记录：**{data.get('output_rows') or 'N/A'}** 条
- 因子截面股票数量：**{factor.get('stock_count') or 'N/A'}**
- 板块数量：**{factor.get('sector_count') or 'N/A'}**

数据覆盖行情、财务报表、财务指标、分析师预测/目标价、业绩预告与快报、股东回报、交易状态及行业分类等信息。报告只总结工作流实际读取和验证后的结果，不额外补造缺失基本面数据。

### 板块分布

| 板块 | 股票数量 |
|---|---:|
{chr(10).join(f"| {sector} | {count} |" for sector, count in (factor.get('sector_counts') or {}).items())}

## 3. 方法框架

现有策略保持原量化逻辑不变，完整决策链为：

**指定股票池 → 数据清洗与一致性检查 → PIT 时点处理 → 多因子构建 → 板块内横截面评分 → Alpha 排序 → 风险约束 → 股票选择 → 仓位配置 → 报告输出**。

其中 PIT 控制要求财务、分析师、事件等数据的可获得日期不晚于组合形成日，避免历史决策使用未来信息；行情因子与回测统一使用同一价格真值源。

## 4. 多因子体系

当前因子体系按六大板块分别配置组权重。不同板块允许因子侧重点不同，但总体覆盖以下主要维度：

| 因子组 | 各板块配置权重范围 |
|---|---:|
{factor_table}

可用原子因子数量为 **{factor.get('available_factor_count', 0)}**。不可用因子组：**{', '.join(factor.get('unavailable_groups') or []) or '无'}**。

## 5. 市场环境判断

形成日对应的基准市场状态为 **{regime_cn}**。基准20日动量为 {_pct(market.get('benchmark_momentum_20'))}，60日动量为 {_pct(market.get('benchmark_momentum_60'))}，20日年化波动率为 {_pct(market.get('benchmark_volatility_20'))}，过去120日回撤约 {_pct(market.get('benchmark_drawdown_120'))}。

市场状态仅作为现有量化逻辑中的风险背景，不由报告生成模块重新判断或修改组合。

## 6. 个股选择解释

{stock_text}

## 7. 仓位与风险结构

### 板块仓位

| 板块 | 组合权重 |
|---|---:|
{sector_rows}

组合最终权重严格来自原 `portfolio_skill.py` 的计算结果。报告生成阶段不会重新排序股票、修改仓位或进行二次主观调整。

主要组合风险包括：

1. **市场系统性风险**：整体市场快速下跌可能导致多只持仓同步回撤。
2. **板块集中风险**：高权重板块的共同冲击可能放大组合短期波动。
3. **个股风险**：公司基本面、交易状态或预期发生突变时，历史因子关系可能失效。
4. **模型风险**：历史有效的横截面关系并不保证在未来评测窗口持续有效。
5. **数据风险**：策略表现依赖形成日前可获得数据的完整性和时效性。

{backtest_section}
{rolling_section}

## 9. 可复现性与资源消耗

本报告直接读取工作流已经生成的 `data_quality_report.json`、`factor_summary_new.json`、`portfolio_result.csv`、`portfolio_explanation.json`、回测/滚动验证文件以及资源日志。报告层本身不改变任何投资决策结果。

| 资源指标 | 数值 |
|---|---:|
| 端到端运行时间 | {_value_with_unit(resources.get('elapsed_seconds'), 's')} |
| Token 输入 | {token_info.get('input', 0)} |
| Token 输出 | {token_info.get('output', 0)} |
| Token 总量 | {token_info.get('total', 0)} |
| 峰值进程内存 | {_value_with_unit(peak.get('process_rss_mb'), 'MB')} |
| 峰值 GPU 利用率 | {_value_with_unit(peak.get('gpu_utilization_percent'), '%')} |
| 峰值 GPU 显存 | {_value_with_unit(peak.get('gpu_memory_used_mb'), 'MB')} |

> 当前确定性量化流水线本身不调用模型，因此其 Token 记录通常为 0；若 Agent 外层产生模型调用，应由 JiuwenSwarm 的请求级资源记录单独统计并在最终提交时一并提供。

## 10. 最终提交结果说明

- 最终组合明细：`final/portfolio/portfolio_detail.csv`
- 官方投资组合结果：`final/submission/Portfolio.json`
- 本报告：`final/report/quantitative_investment_report.md`
- 汇总结果：`final/final_summary.json`
- 风险与因子证据：`final/evidence/`
- 资源日志：`final/resources/`

## 11. 风险提示

本报告为算法竞赛场景下的量化研究产物。所有收益、回撤、Rank IC、因子排名和风险指标均基于历史数据或当前形成日截面计算，不能视为对未来市场表现的保证。最终投资组合应以赛事规定的数据时点、投资范围和提交格式为准。
"""
    return report



def _write_official_submission(final_root: Path, summary: dict[str, Any], *, mode: str) -> dict[str, Any]:
    """Write the competition sample-compatible submission structure.

    Official sample schema:
      Portfolio.json -> {"six_digit_code": weight, ...}
      个股投资研报/<six_digit_code>.md
    """
    submission_dir = final_root / "submission"
    report_dir = submission_dir / "个股投资研报"
    submission_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    holdings = (summary.get("portfolio") or {}).get("holdings") or []
    portfolio_map = {
        str(item.get("code", "")).zfill(6): round(float(item.get("weight", 0.0)), 8)
        for item in holdings
        if str(item.get("code", "")).strip()
    }
    if mode == "live" and not portfolio_map:
        raise ValueError("official Portfolio.json cannot be empty in live mode")
    if any(not code.isdigit() or len(code) != 6 for code in portfolio_map):
        raise ValueError("Portfolio.json contains a non-six-digit stock code")
    if any(weight < 0 or not np.isfinite(weight) for weight in portfolio_map.values()):
        raise ValueError("Portfolio.json contains an invalid weight")
    stock_weight = float(sum(portfolio_map.values()))
    if stock_weight > 1.0 + 1e-6:
        raise ValueError(f"Portfolio.json stock weight exceeds 1: {stock_weight}")

    portfolio_json = submission_dir / "Portfolio.json"
    portfolio_json.write_text(
        json.dumps(portfolio_map, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    for item in holdings:
        code = str(item.get("code", "")).zfill(6)
        reasons = "\n".join(f"- {reason}" for reason in (item.get("reasons") or [])) or "- 依据现有量化工作流进入最终组合。"
        text = f"""# {item.get('name', '')}（{code}）个股投资研报

> 本研报由现有量化投资工作流的确定性结果自动生成，仅用于本次算法竞赛，不构成现实投资建议。

## 1. 最终投资结论

- 股票代码：`{code}`
- 股票名称：{item.get('name', '')}
- 所属板块：{item.get('sector', '')}
- 最终持仓比例：{_pct(item.get('weight'))}
- 20日 Alpha 得分：{_num(item.get('alpha_score_20d'))}
- 综合因子得分：{_num(item.get('composite_score'))}
- 风险控制得分：{_num(item.get('risk_control_score'))}
- 60日年化波动率：{_pct(item.get('volatility_60'))}

## 2. 入选逻辑

{reasons}

## 3. 仓位决策依据

该股票的最终持仓比例由原 `portfolio_skill.py` 在股票评分、风险指标、单股仓位约束、板块仓位约束及总仓位约束下统一计算得到。报告生成模块不会对原始仓位进行二次调整。

## 4. 风险评估

- **市场风险**：整体市场快速调整可能导致该股票与组合同步回撤。
- **板块风险**：所属板块的共同冲击可能影响该股票短期表现。
- **个股风险**：公司基本面、交易状态和市场预期变化可能导致历史因子失效。
- **模型风险**：历史因子与 Alpha 排名不能保证未来持续有效。

## 5. 与最终组合的一致性

本文件中的持仓比例与 `../Portfolio.json` 以及总量化投资报告中的最终投资组合保持一致。
"""
        (report_dir / f"{code}.md").write_text(text, encoding="utf-8")

    audit = {
        "schema": "official-sample-compatible-v1",
        "portfolio_file": "Portfolio.json",
        "individual_report_dir": "个股投资研报",
        "selected_stocks": len(portfolio_map),
        "stock_weight": stock_weight,
        "cash_weight": max(0.0, 1.0 - stock_weight),
        "portfolio_matches_summary": True,
    }
    (submission_dir / "submission_validation.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "submission_dir": str(submission_dir),
        "portfolio_json": str(portfolio_json),
        "individual_report_dir": str(report_dir),
        "submission_validation": str(submission_dir / "submission_validation.json"),
    }

def build_final_outputs(output: Path, *, mode: str) -> dict[str, Any]:
    """Consolidate raw workflow artifacts under ``output/final``.

    Existing raw artifacts remain untouched for audit/reproducibility.
    """
    output = output.resolve()
    final_root = output / "final"
    report_dir = final_root / "report"
    portfolio_dir = final_root / "portfolio"
    evidence_dir = final_root / "evidence"
    resources_dir = final_root / "resources"
    for directory in (report_dir, portfolio_dir, evidence_dir, resources_dir):
        directory.mkdir(parents=True, exist_ok=True)

    quality = _load_json(output / "data_quality_report.json")
    factor_summary = _load_json(output / "factor_summary_new.json")
    explanation = _load_json(output / "portfolio_explanation.json")
    metrics = _load_json(output / "backtest_metrics.json")
    rolling = _load_json(output / "rolling_alpha_validation.json")
    resource = _load_json(output / "resource_log.json")
    run_summary = _load_json(output / "run_summary.json")

    portfolio_path = output / "portfolio_result.csv"
    if not portfolio_path.exists():
        raise FileNotFoundError(f"missing workflow artifact: {portfolio_path}")
    portfolio = pd.read_csv(portfolio_path, dtype={"code": "string"})

    summary = _make_summary(
        mode=mode,
        quality=quality,
        factor_summary=factor_summary,
        explanation=explanation,
        portfolio=portfolio,
        metrics=metrics,
        rolling=rolling,
        resource=resource,
        run_summary=run_summary,
    )
    (final_root / "final_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    report = _report_markdown(summary, factor_summary)
    (report_dir / "quantitative_investment_report.md").write_text(
        report,
        encoding="utf-8",
    )

    portfolio.to_csv(
        portfolio_dir / "portfolio_detail.csv",
        index=False,
        encoding="utf-8-sig",
    )
    _copy_if_exists(
        output / "competition_portfolio.csv",
        portfolio_dir / "competition_portfolio.csv",
    )
    _copy_if_exists(
        output / "competition_portfolio_validation.json",
        portfolio_dir / "competition_portfolio_validation.json",
    )

    evidence_files = [
        "data_quality_report.json",
        "factor_summary_new.json",
        "factor_validation_new.json",
        "factor_lineage_new.json",
        "factor_coverage_new.csv",
        "portfolio_explanation.json",
        "backtest_metrics.json",
        "backtest_daily.csv",
        "rolling_alpha_validation.json",
    ]
    copied_evidence = []
    for name in evidence_files:
        if _copy_if_exists(output / name, evidence_dir / name):
            copied_evidence.append(name)

    copied_resources = []
    for name in ("resource_log.json", "workflow_log.json"):
        if _copy_if_exists(output / name, resources_dir / name):
            copied_resources.append(name)

    official_submission = _write_official_submission(final_root, summary, mode=mode)

    return {
        "final_root": str(final_root),
        "report": str(report_dir / "quantitative_investment_report.md"),
        "portfolio_detail": str(portfolio_dir / "portfolio_detail.csv"),
        "competition_portfolio": (
            str(portfolio_dir / "competition_portfolio.csv")
            if (portfolio_dir / "competition_portfolio.csv").exists()
            else None
        ),
        "final_summary": str(final_root / "final_summary.json"),
        "evidence_files": copied_evidence,
        "resource_files": copied_resources,
        "official_submission": official_submission,
        "portfolio_json": official_submission["portfolio_json"],
    }



def _format_metric(value: Any, digits: int = 4) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "N/A"


def _pool_decision_reasons(row: pd.Series, selected_codes: set[str]) -> list[str]:
    code = str(row.get("code", "")).zfill(6)
    if code in selected_codes:
        return [
            "Selected by the deterministic portfolio engine after factor ranking, eligibility screening and portfolio constraints.",
            f"Final weight is {_pct(row.get('final_weight', 0.0))}.",
        ]
    reasons = ["Final portfolio weight is 0.00%; this security was not selected by the agent."]
    if not bool(row.get("eligible_flag", False)):
        detail = str(row.get("exclusion_reasons", "eligibility screen failed"))
        reasons.append(f"Eligibility result: {detail}.")
    if not bool(row.get("tradable_on_formation_date", True)):
        reasons.append("Not tradable on the portfolio formation date.")
    if bool(row.get("current_suspension_flag", False)):
        reasons.append("Trading suspension flag was active on the formation date.")
    confidence = pd.to_numeric(pd.Series([row.get("alpha_confidence_score")]), errors="coerce").iloc[0]
    if pd.notna(confidence) and confidence < 0.65:
        reasons.append(f"Alpha confidence {_format_metric(confidence)} is below the 0.650 risk gate.")
    risk = pd.to_numeric(pd.Series([row.get("risk_control_score")]), errors="coerce").iloc[0]
    if pd.notna(risk) and risk < -0.55:
        reasons.append(f"Risk control score {_format_metric(risk)} is below the -0.550 risk gate.")
    rank = pd.to_numeric(pd.Series([row.get("alpha_rank_20d")]), errors="coerce").iloc[0]
    if pd.notna(rank):
        reasons.append(f"20-day Alpha rank is {int(rank)}; selected names must also pass diversification and exposure constraints.")
    if len(reasons) == 1:
        reasons.append("It passed basic availability checks but was not retained after ranking, diversification and risk-budget constraints.")
    return reasons


def _write_official_submission(final_root: Path, summary: dict[str, Any], *, mode: str) -> dict[str, str]:
    """Write portfolio JSON and one agent-produced decision report per pool member."""
    submission_dir = final_root / "submission"
    report_dir = submission_dir / "个股投资研报"
    submission_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    scores_path = final_root.parent / "factor_scores_new.parquet"
    if not scores_path.is_file():
        raise FileNotFoundError(f"missing factor score artifact for pool reports: {scores_path}")
    scores = pd.read_parquet(scores_path)
    scores["code"] = scores["code"].astype("string").str.zfill(6)
    scores = scores.drop_duplicates("code").sort_values("code").reset_index(drop=True)
    if scores.empty:
        raise ValueError("official stock pool is empty")

    holdings = (summary.get("portfolio") or {}).get("holdings") or []
    weight_by_code = {str(item.get("code", "")).zfill(6): float(item.get("weight") or 0.0) for item in holdings}
    selected = {code for code, weight in weight_by_code.items() if weight > 1e-8}
    scores["final_weight"] = scores["code"].map(weight_by_code).fillna(0.0)
    all_cash = not selected
    portfolio_map = (
        {code: 0.0 for code in scores["code"].tolist()}
        if all_cash
        else {code: round(weight, 8) for code, weight in sorted(weight_by_code.items()) if weight > 1e-8}
    )
    portfolio_json = submission_dir / "Portfolio.json"
    portfolio_json.write_text(json.dumps(portfolio_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for _, row in scores.iterrows():
        code = str(row["code"]).zfill(6)
        decision = "SELECTED" if code in selected else "NOT SELECTED"
        reasons = "\n".join(f"- {reason}" for reason in _pool_decision_reasons(row, selected))
        report = f"""# Agent Investment Decision Report: {row.get('name', '')} ({code})

## Final decision

- Decision: **{decision}**
- Final portfolio weight: **{_pct(row.get('final_weight', 0.0))}**
- Formation date: `{summary.get('formation_date')}`
- Sector: {row.get('sector', 'N/A')}

## Agent evidence

- 20-day Alpha score: {_format_metric(row.get('alpha_score_20d'))}
- 20-day Alpha rank: {_format_metric(row.get('alpha_rank_20d'), 0)}
- Composite factor score: {_format_metric(row.get('composite_score'))}
- Risk-control score: {_format_metric(row.get('risk_control_score'))}
- Alpha confidence: {_format_metric(row.get('alpha_confidence_score'))}
- 60-day annualized volatility: {_pct(row.get('volatility_60'))}
- Tradable on formation date: {bool(row.get('tradable_on_formation_date', False))}
- Eligible after data checks: {bool(row.get('eligible_flag', False))}

## Decision rationale

{reasons}

## Method and consistency

This report is generated by the Agent workflow from the factor-score artifact and the portfolio engine output. The report generator does not manually select securities or alter weights. The weight is identical to `Portfolio.json`; an all-cash decision writes every official-pool code with value `0.0`.
"""
        (report_dir / f"{code}.md").write_text(report, encoding="utf-8")

    stock_weight = float(sum(portfolio_map.values()))
    audit = {
        "schema": "official-sample-compatible-v2",
        "portfolio_file": "Portfolio.json",
        "individual_report_dir": "个股投资研报",
        "official_pool_size": int(len(scores)),
        "individual_reports_generated": int(len(scores)),
        "individual_reports_cover_official_pool": True,
        "selected_stocks": int(len(selected)),
        "stock_weight": stock_weight,
        "cash_weight": max(0.0, 1.0 - stock_weight),
        "all_cash": all_cash,
        "all_cash_json_contains_every_official_code": (not all_cash) or len(portfolio_map) == len(scores),
        "portfolio_matches_summary": True,
        "decision_source": "factor_scores_new.parquet + portfolio_result.csv",
    }
    (submission_dir / "submission_validation.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "submission_dir": str(submission_dir),
        "portfolio_json": str(portfolio_json),
        "individual_report_dir": str(report_dir),
        "submission_validation": str(submission_dir / "submission_validation.json"),
    }
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "Consolidate an existing workflow output directory into the final "
            "competition-facing report/package without recalculating the strategy."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Existing workflow output directory containing portfolio_result.csv.",
    )
    parser.add_argument(
        "--mode",
        choices=["backtest", "live"],
        required=True,
        help="Mode of the existing output directory.",
    )
    args = parser.parse_args()
    info = build_final_outputs(args.output, mode=args.mode)
    print("=" * 60)
    print("Final output package generated")
    print("=" * 60)
    print(f"[REPORT] {info['report']}")
    if info.get("portfolio_json"):
        print(f"[SUBMISSION] {info['portfolio_json']}")
    print(f"[SUMMARY] {info['final_summary']}")
    print("=" * 60)


if __name__ == "__main__":
    main()
