"""Data Skill: standardize, validate, cache and package daily stock data."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from universe import OFFICIAL_UNIVERSE


REQUIRED_COLUMNS = {
    "date",
    "code",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "return",
    "adj_close",
    "market_type",
    "trade_status",
    "pre_close",
    "change_ratio",
    "limit_down",
    "limit_up",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_data_skill(input_path: Path, output: Path, start_date=None, end_date=None):
    raw = pd.read_csv(input_path, dtype={"code": "string"})
    missing_columns = sorted(REQUIRED_COLUMNS - set(raw.columns))
    if missing_columns:
        raise ValueError(f"missing required columns: {missing_columns}")

    source_rows = len(raw)
    data = raw.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data["code"] = data["code"].str.extract(r"(\d{6})", expand=False)
    official_codes = set(OFFICIAL_UNIVERSE)
    non_pool_rows = int((~data["code"].isin(official_codes)).sum())
    data = data[data["code"].isin(official_codes)].copy()
    if start_date:
        data = data[data["date"] >= pd.Timestamp(start_date)]
    if end_date:
        data = data[data["date"] <= pd.Timestamp(end_date)]

    numeric = sorted(REQUIRED_COLUMNS - {"date", "code"})
    for column in numeric:
        data[column] = pd.to_numeric(data[column], errors="coerce")

    duplicate_rows = int(data.duplicated(["code", "date"], keep="last").sum())
    data = data.drop_duplicates(["code", "date"], keep="last")
    invalid_date_rows = int(data["date"].isna().sum())
    data = data.dropna(subset=["date", "code", "open", "high", "low", "close"])

    ohlc_invalid = (
        (data["high"] < data[["open", "close", "low"]].max(axis=1))
        | (data["low"] > data[["open", "close", "high"]].min(axis=1))
        | (data[["open", "high", "low", "close"]] <= 0).any(axis=1)
    )
    negative_activity = (data["volume"] < 0) | (data["amount"] < 0)
    invalid_market_rows = int((ohlc_invalid | negative_activity).sum())
    data = data[~(ohlc_invalid | negative_activity)].copy()

    data["name"] = data["code"].map(lambda code: OFFICIAL_UNIVERSE[code][0])
    data["sector"] = data["code"].map(lambda code: OFFICIAL_UNIVERSE[code][1])
    data = data.sort_values(["date", "code"]).reset_index(drop=True)
    data["return"] = data["return"].fillna(
        data.groupby("code")["adj_close"].pct_change()
    )
    data["change_ratio"] = data["change_ratio"].fillna(data["return"])

    covered = sorted(data["code"].unique().tolist())
    missing_official = sorted(official_codes - set(covered))
    report = {
        "source": str(input_path.resolve()),
        "source_sha256": _sha256(input_path),
        "source_rows": source_rows,
        "output_rows": len(data),
        "date_min": data["date"].min().date().isoformat(),
        "date_max": data["date"].max().date().isoformat(),
        "official_pool_size": len(official_codes),
        "covered_stocks": len(covered),
        "missing_official_codes": missing_official,
        "excluded_non_pool_rows": non_pool_rows,
        "duplicate_rows_removed": duplicate_rows,
        "invalid_date_rows_removed": invalid_date_rows,
        "invalid_market_rows_removed": invalid_market_rows,
        "missing_values": {
            column: int(count) for column, count in data.isna().sum().items()
        },
        "checks": {
            "unique_code_date": not data.duplicated(["code", "date"]).any(),
            "valid_ohlc": bool(
                (
                    (data["high"] >= data[["open", "close", "low"]].max(axis=1))
                    & (data["low"] <= data[["open", "close", "high"]].min(axis=1))
                ).all()
            ),
            "nonnegative_activity": bool(
                ((data["volume"] >= 0) & (data["amount"] >= 0)).all()
            ),
            "full_official_pool": not missing_official,
        },
    }
    if data.empty:
        raise ValueError("no valid official-pool rows remain after filtering")
    data.to_parquet(output / "price_data.parquet", index=False)
    (output / "data_quality_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return data, report
