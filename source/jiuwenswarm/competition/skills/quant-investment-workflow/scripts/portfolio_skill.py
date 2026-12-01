"""Portfolio construction driven by point-in-time factor and risk outputs."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


PROFILE_CONFIG = {
    "balanced": {
        "alpha_weight": 0.80,
        "risk_weight": 0.15,
        "confidence_weight": 0.05,
        "min_confidence": 0.65,
        "risk_control_floor": -0.55,
        "min_alpha_score": 0.30,
        "max_positions": 4,
        "max_sector_names": 2,
        "max_sector_name_ratio": 0.30,
        "exposure_by_regime": {"risk_on": 1.00, "neutral": 0.90, "risk_off": 0.75},
    },
    "defensive": {
        "alpha_weight": 0.50,
        "risk_weight": 0.45,
        "confidence_weight": 0.05,
        "min_confidence": 0.70,
        "risk_control_floor": -0.40,
        "max_sector_name_ratio": 0.25,
        "exposure_by_regime": {"risk_on": 0.90, "neutral": 0.80, "risk_off": 0.65},
    },
    "return_seeking": {
        "alpha_weight": 0.80,
        "risk_weight": 0.15,
        "confidence_weight": 0.05,
        "min_confidence": 0.65,
        "risk_control_floor": -0.70,
        "max_sector_name_ratio": 0.35,
        "exposure_by_regime": {"risk_on": 1.00, "neutral": 0.95, "risk_off": 0.85},
    },
}


def _rank_unit_interval(values: pd.Series, *, higher_is_better: bool) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric.rank(
        pct=True,
        ascending=higher_is_better,
        method="average",
    ).fillna(0.5)


def _add_balanced_scores(
    scores: pd.DataFrame, selection_score: str, profile: str
) -> pd.DataFrame:
    if profile not in PROFILE_CONFIG:
        raise ValueError(f"unsupported portfolio profile: {profile}")
    required = {
        "alpha_confidence_score",
        "risk_control_score",
        "downside_volatility_60",
        "max_drawdown_120",
        "idio_volatility_120",
    }
    missing = sorted(required - set(scores.columns))
    if missing:
        raise ValueError(
            "balanced portfolio requires factor outputs that are missing: "
            f"{missing}"
        )

    config = PROFILE_CONFIG[profile]
    result = scores.copy()
    result["alpha_signal_rank"] = _rank_unit_interval(
        result[selection_score], higher_is_better=True
    )
    result["risk_quality_score"] = (
        0.35 * _rank_unit_interval(result["risk_control_score"], higher_is_better=True)
        + 0.25 * _rank_unit_interval(
            result["downside_volatility_60"], higher_is_better=False
        )
        + 0.25 * _rank_unit_interval(
            result["max_drawdown_120"], higher_is_better=False
        )
        + 0.15 * _rank_unit_interval(
            result["idio_volatility_120"], higher_is_better=False
        )
    )
    confidence = pd.to_numeric(
        result["alpha_confidence_score"], errors="coerce"
    ).fillna(0.0)
    result["portfolio_score"] = (
        config["alpha_weight"] * result["alpha_signal_rank"]
        + config["risk_weight"] * result["risk_quality_score"]
        + config["confidence_weight"] * confidence.clip(0.0, 1.0)
    )
    return result


def _select_diversified(
    candidates: pd.DataFrame,
    top_n: int,
    max_sector_names: int,
    ranking_column: str,
) -> pd.DataFrame:
    selected: list[int] = []
    sector_counts: dict[str, int] = {}
    ranked = candidates.sort_values(
        [ranking_column, "code"], ascending=[False, True], kind="mergesort"
    )
    for index, row in ranked.iterrows():
        sector = str(row["sector"])
        if sector_counts.get(sector, 0) >= max_sector_names:
            continue
        selected.append(index)
        sector_counts[sector] = sector_counts.get(sector, 0) + 1
        if len(selected) == top_n:
            break
    return candidates.loc[selected].reset_index(drop=True)


def _risk_aware_exposure(
    selected: pd.DataFrame,
    requested_exposure: float,
    profile: str,
) -> tuple[float, str]:
    regimes = selected.get("market_regime", pd.Series(dtype="object")).dropna()
    regime = str(regimes.iloc[0]).lower() if not regimes.empty else "neutral"
    regime_cap = PROFILE_CONFIG[profile]["exposure_by_regime"].get(regime, 0.90)
    return min(float(requested_exposure), float(regime_cap)), regime


def _initial_weights(
    selected: pd.DataFrame,
    method: str,
    score_column: str,
) -> pd.Series:
    if method == "equal":
        raw = pd.Series(1.0, index=selected.index)
    elif method == "score":
        raw = selected[score_column] - selected[score_column].min() + 0.05
    else:
        # Risk enters through hard eligibility gates, sector caps and cash; equal core
        # weights keep a high-alpha name from being mechanically diluted by volatility.
        raw = pd.Series(1.0, index=selected.index)
    return raw / raw.sum()


def _constrain(
    weights: pd.Series,
    selected: pd.DataFrame,
    max_weight: float,
    max_sector_weight: float,
    gross_exposure: float,
) -> pd.Series:
    weights = weights.astype(float).clip(lower=0)
    for _ in range(100):
        changed = False
        over_name = weights > max_weight + 1e-12
        if over_name.any():
            excess = float((weights[over_name] - max_weight).sum())
            weights[over_name] = max_weight
            eligible = ~over_name
            if eligible.any() and weights[eligible].sum() > 0:
                weights[eligible] += excess * weights[eligible] / weights[eligible].sum()
            changed = True
        sectors = selected["sector"]
        for sector in sectors.unique():
            mask = sectors == sector
            total = float(weights[mask].sum())
            if total > max_sector_weight + 1e-12:
                excess = total - max_sector_weight
                weights[mask] *= max_sector_weight / total
                eligible = ~mask
                if eligible.any() and weights[eligible].sum() > 0:
                    weights[eligible] += excess * weights[eligible] / weights[eligible].sum()
                changed = True
        if not changed:
            break
    weights = weights.clip(upper=max_weight)
    invested = min(float(weights.sum()), gross_exposure)
    if weights.sum() > 0:
        weights *= invested / weights.sum()
    return weights


def run_portfolio_skill(
    scores: pd.DataFrame,
    output: Path,
    *,
    top_n: int = 4,
    method: str = "risk_adjusted",
    max_weight: float = 0.12,
    max_sector_weight: float = 0.24,
    gross_exposure: float = 1.0,
    selection_score: str = "alpha_score_20d",
    profile: str = "balanced",
) -> tuple[pd.DataFrame, dict]:
    if selection_score not in scores:
        raise ValueError(f"selection score is missing from factor output: {selection_score}")
    if top_n < 1 or max_weight <= 0 or max_sector_weight <= 0:
        raise ValueError("top_n, max_weight and max_sector_weight must be positive")

    config = PROFILE_CONFIG.get(profile)
    if config is None:
        raise ValueError(f"unsupported portfolio profile: {profile}")
    scored = _add_balanced_scores(scores, selection_score, profile)
    eligibility = scored[selection_score].notna()
    if method == "risk_adjusted":
        eligibility &= scored[
            ["volatility_60", "downside_volatility_60", "idio_volatility_120"]
        ].notna().all(axis=1)
        eligibility &= scored["alpha_confidence_score"].ge(config["min_confidence"])
        eligibility &= scored["risk_control_score"].ge(config["risk_control_floor"])
        min_alpha_score = config.get("min_alpha_score")
        if min_alpha_score is not None:
            eligibility &= scored[selection_score].ge(min_alpha_score)
    if "eligible_flag" in scored:
        eligibility &= scored["eligible_flag"].fillna(False).astype(bool)

    ranking_column = selection_score
    candidates = scored.loc[eligibility].copy()
    target_count = min(top_n, int(config.get("max_positions", top_n)))
    max_sector_names = int(
        config.get(
            "max_sector_names",
            max(1, int(np.ceil(target_count * config["max_sector_name_ratio"]))),
        )
    )
    eligible = _select_diversified(
        candidates,
        top_n=target_count,
        max_sector_names=max_sector_names,
        ranking_column=ranking_column,
    )
    # An all-cash decision is valid for the competition. Do not turn the
    # absence of eligible securities into a workflow failure.
    exposure_reference = eligible if not eligible.empty else scored
    effective_exposure, market_regime = _risk_aware_exposure(
        exposure_reference, gross_exposure, profile
    )
    if eligible.empty:
        weights = pd.Series(dtype=float, index=eligible.index)
    else:
        weights = _initial_weights(eligible, method, selection_score)
        weights = _constrain(
            weights, eligible, max_weight, max_sector_weight, effective_exposure
        )
    eligible["weight"] = weights
    eligible = eligible[eligible["weight"] > 1e-8].copy()
    invested = float(eligible["weight"].sum())
    cash = max(0.0, 1.0 - invested)

    result_columns = [
        "code",
        "name",
        "sector",
        "weight",
        "alpha_score_20d",
        "alpha_rank_20d",
        "composite_score",
        "rank",
        "risk_control_score",
        "risk_quality_score",
        "portfolio_score",
        "alpha_confidence_score",
        "volatility_60",
        "downside_volatility_60",
        "max_drawdown_120",
        "idio_volatility_120",
    ]
    result = eligible[
        [column for column in result_columns if column in eligible]
    ].copy()
    result["selection_score_name"] = selection_score
    result["selection_score"] = eligible[selection_score].to_numpy()
    if cash > 1e-8:
        cash_row = {column: np.nan for column in result.columns}
        cash_row.update(
            {
                "code": "CASH",
                "name": "Cash",
                "sector": "Cash",
                "weight": cash,
                "volatility_60": 0.0,
                "selection_score_name": selection_score,
            }
        )
        result = pd.concat([result, pd.DataFrame([cash_row])], ignore_index=True)
    result.to_csv(output / "portfolio_result.csv", index=False, encoding="utf-8-sig")

    sector_weights = eligible.groupby("sector")["weight"].sum().to_dict()
    selected_columns = [
        "code",
        "name",
        "sector",
        "weight",
        selection_score,
        "risk_control_score",
        "risk_quality_score",
        "portfolio_score",
        "alpha_confidence_score",
        "volatility_60",
        "downside_volatility_60",
        "max_drawdown_120",
        "idio_volatility_120",
    ]
    explanation = {
        "selection_score": selection_score,
        "weight_method": method,
        "profile": profile,
        "constraints": {
            "top_n": top_n,
            "max_weight": max_weight,
            "max_sector_weight": max_sector_weight,
            "requested_gross_exposure": gross_exposure,
            "effective_gross_exposure": effective_exposure,
            "max_sector_names": max(
                1, int(np.ceil(top_n * config["max_sector_name_ratio"]))
            ),
            "min_alpha_confidence": config["min_confidence"],
            "risk_control_floor": config["risk_control_floor"],
        },
        "market_regime": market_regime,
        "invested_weight": invested,
        "cash_weight": cash,
        "sector_weights": sector_weights,
        "selected": eligible[
            [column for column in selected_columns if column in eligible]
        ].to_dict("records"),
        "selection_reason": (
            f"Rank {selection_score} with factor confidence and risk controls; penalize "
            "downside volatility, trailing drawdown and idiosyncratic risk; then apply "
            "sector-name, position, sector-weight and regime-aware exposure limits."
        ),
        "risk_note": (
            "Fixed formation-date weights; no look-ahead or in-window rebalance. "
            "Cash is retained when the factor market regime reduces the risk budget."
        ),
    }
    (output / "portfolio_explanation.json").write_text(
        json.dumps(explanation, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return result, explanation
