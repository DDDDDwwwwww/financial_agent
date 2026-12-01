"""Point-in-time, sector-aware factor engine for the official 49-stock pool.

The module intentionally keeps all source-column knowledge in DEFAULT_FIELD_MAP.
Every calculation below consumes canonical field names, which makes source schema
changes auditable and configurable without changing factor formulas.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Mapping

import numpy as np
import pandas as pd


SECTOR_FINANCE = "金融"
SECTOR_CONSUMER = "消费"
SECTOR_ENERGY = "新能源/电力"
SECTOR_TECH = "科技/AI/半导体"
SECTOR_CYCLICAL = "周期/资源"
SECTOR_MANUFACTURING = "高端制造/基建"


DEFAULT_SECTOR_MAP = {
    "601318": SECTOR_FINANCE,
    "600036": SECTOR_FINANCE,
    "601688": SECTOR_FINANCE,
    "601398": SECTOR_FINANCE,
    "601288": SECTOR_FINANCE,
    "601988": SECTOR_FINANCE,
    "600000": SECTOR_FINANCE,
    "601998": SECTOR_FINANCE,
    "600519": SECTOR_CONSUMER,
    "000858": SECTOR_CONSUMER,
    "600887": SECTOR_CONSUMER,
    "603288": SECTOR_CONSUMER,
    "600660": SECTOR_CONSUMER,
    "000333": SECTOR_CONSUMER,
    "000651": SECTOR_CONSUMER,
    "601888": SECTOR_CONSUMER,
    "600809": SECTOR_CONSUMER,
    "300750": SECTOR_ENERGY,
    "002594": SECTOR_ENERGY,
    "601012": SECTOR_ENERGY,
    "300274": SECTOR_ENERGY,
    "600900": SECTOR_ENERGY,
    "600438": SECTOR_ENERGY,
    "600089": SECTOR_ENERGY,
    "600212": SECTOR_ENERGY,
    "688981": SECTOR_TECH,
    "600584": SECTOR_TECH,
    "600183": SECTOR_TECH,
    "300308": SECTOR_TECH,
    "300394": SECTOR_TECH,
    "603501": SECTOR_TECH,
    "600703": SECTOR_TECH,
    "600570": SECTOR_TECH,
    "600845": SECTOR_TECH,
    "603986": SECTOR_TECH,
    "688041": SECTOR_TECH,
    "601899": SECTOR_CYCLICAL,
    "600309": SECTOR_CYCLICAL,
    "601600": SECTOR_CYCLICAL,
    "600028": SECTOR_CYCLICAL,
    "601088": SECTOR_CYCLICAL,
    "600547": SECTOR_CYCLICAL,
    "600426": SECTOR_CYCLICAL,
    "601168": SECTOR_CYCLICAL,
    "600031": SECTOR_MANUFACTURING,
    "601766": SECTOR_MANUFACTURING,
    "601668": SECTOR_MANUFACTURING,
    "601186": SECTOR_MANUFACTURING,
    "002475": SECTOR_MANUFACTURING,
}


DEFAULT_FIELD_MAP: dict[str, dict[str, str]] = {
    "TRD_Co.csv": {
        "Stkcd": "code",
        "Stknme": "name",
        "Listdt": "listing_date",
        "Conme": "company_name",
        "Indcd": "industry_code",
        "Indnme": "industry_name",
        "Nindcd": "legacy_industry_code",
        "Nindnme": "legacy_industry_name",
        "Nnindcd": "detailed_industry_code",
        "Nnindnme": "detailed_industry_name",
        "IndcdZX": "citic_industry_code",
        "IndnmeZX": "citic_industry_name",
        "PROVINCE": "province",
        "CITY": "city",
    },
    "STK_LISTEDCOINFOANL.csv": {
        "Symbol": "code",
        "ShortName": "name",
        "EndDate": "company_info_date",
        "IndustryNameD": "detailed_industry_name",
        "IndustryCodeD": "detailed_industry_code",
        "LISTINGDATE": "listing_date",
        "MAINBUSSINESS": "main_business",
        "LISTINGSTATE": "listing_state",
    },
    "IAR_Rept.csv": {
        "Stkcd": "code",
        "Reptyp": "report_period_type",
        "Accper": "period_end",
        "Annodt": "source_available_date",
    },
    "TRD_Dalyr.csv": {
        "Stkcd": "code",
        "Trddt": "date",
        "Opnprc": "open_price",
        "Hiprc": "high_price",
        "Loprc": "low_price",
        "Clsprc": "close_price",
        "Dnshrtrd": "daily_volume",
        "Dnvaltrd": "daily_amount",
        "Dsmvosd": "float_market_value",
        "Dsmvtll": "total_market_value",
        "Dretwd": "daily_total_return",
        "Dretnd": "daily_price_return",
        "Adjprcwd": "adjusted_close_total_return",
        "Adjprcnd": "adjusted_close_price_return",
        "Markettype": "market_type",
        "Trdsta": "trade_status",
        "PreClosePrice": "previous_close",
        "ChangeRatio": "close_change_ratio",
        "LimitDown": "limit_down_price",
        "LimitUp": "limit_up_price",
    },
    "TRD_Index.csv": {
        "Indexcd": "index_code",
        "Trddt": "date",
        "Opnindex": "index_open",
        "Hiindex": "index_high",
        "Loindex": "index_low",
        "Clsindex": "index_close",
        "Retindex": "index_return",
    },
    "TRD_AdjustFactor.csv": {
        "Symbol": "code",
        "TradingDate": "date",
        "FwardFactor": "forward_adjust_factor",
        "BwardFactor": "backward_adjust_factor",
        "CumulateFwardFactor": "cumulative_forward_adjust_factor",
        "CumulateBwardFactor": "cumulative_backward_adjust_factor",
    },
    "FI_T1.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "Source": "financial_source",
        "F010801B": "ocf_to_current_liability",
        "F010901B": "cash_interest_coverage",
        "F011201A": "asset_liability_ratio",
        "F012301B": "ocf_to_total_liability",
    },
    "FI_T5.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "Source": "financial_source",
        "F050201B": "roa",
        "F050501B": "roe_end_equity",
        "F050502B": "roe_average_equity",
        "F051201B": "roic",
        "F053301C": "gross_margin_ttm",
        "F051401C": "operating_margin_ttm",
        "F051501C": "net_margin_ttm",
        "F052901C": "cash_to_profit_ttm",
    },
    "FI_T8.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "Source": "financial_source",
        "F080702B": "roe_growth_yoy",
        "F080801B": "eps_growth_qoq",
        "F081002B": "net_profit_growth_yoy_positive_base",
        "F081602C": "revenue_growth_yoy_positive_base",
        "F081003B": "net_profit_growth_yoy_abs_base",
        "F081603B": "revenue_growth_yoy_abs_base",
        "F080603A": "asset_growth_yoy_abs_base",
    },
    "FI_T9.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "Source": "financial_source",
        "F090101C": "eps_ttm_report_capital",
        "F090302C": "parent_eps_ttm_latest_capital",
        "F090501C": "total_revenue_per_share_ttm",
        "F091801C": "ocf_per_share_ttm_report_capital",
        "F091802C": "ocf_per_share_ttm_latest_capital",
    },
    "FI_T10.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Source": "financial_source",
        "F100103C": "pe_ttm_report_date",
        "F100203C": "ps_ttm_report_date",
        "F100401A": "pb_total_equity_report_date",
        "F100701A": "pb_parent_equity_report_date",
        "F100801A": "enterprise_market_value_report_date",
        "F100901A": "tobin_q_report_date",
    },
    "FI_T11.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "Source": "financial_source",
        "F110101B": "cash_dividend_per_share_pre_tax",
        "F110301B": "dividend_payout_ratio",
        "F110501B": "dividend_per_share_growth",
        "F110601B": "cash_dividend_coverage",
    },
    "FS_Combas.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "A001000000": "total_assets",
        "A003101000": "paid_in_capital",
        "A003100000": "parent_equity",
        "A003000000": "total_equity",
        "A004000000": "liability_and_equity_total",
    },
    "FS_Comins.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "B001100000": "total_operating_revenue",
        "B001101000": "operating_revenue",
        "B001201000": "operating_cost",
        "B001300000": "operating_profit",
        "B002000000": "net_profit",
        "B002000101": "parent_net_profit",
    },
    "FS_Comscfd.csv": {
        "Stkcd": "code",
        "Accper": "period_end",
        "Typrep": "statement_type",
        "C001100000": "operating_cash_inflow",
        "C001200000": "operating_cash_outflow",
        "C001000000": "operating_cash_flow",
    },
    "AF_Forecast.csv": {
        "Stkcd": "code",
        "Rptdt": "report_date",
        "Fenddt": "forecast_end_date",
        "ReportID": "report_id",
        "DeclareDate": "source_available_date",
        "AnanmID": "analyst_id",
        "InstitutionID": "institution_id",
        "Feps": "forecast_eps",
        "Fpe": "forecast_pe",
        "Fturnover": "forecast_revenue",
        "FROE": "forecast_roe",
        "ProfitParent": "forecast_parent_net_profit",
    },
    "AF_Bench.csv": {
        "Stkcd": "code",
        "ReportID": "report_id",
        "Rptdt": "report_date",
        "Fenddt": "forecast_end_date",
        "DeclareDate": "source_available_date",
        "AnanmID": "analyst_id",
        "InstitutionID": "institution_id",
        "Stdrank": "standard_rating",
        "Rankchg": "rating_change",
    },
    "AF_TARGETVALUE.csv": {
        "ReportID": "report_id",
        "Stkcd": "code",
        "ReportDate": "report_date",
        "DeclareDate": "source_available_date",
        "PriceTerm": "target_price_term",
        "ObjectPriceMax": "target_price_max",
        "ObjectPriceMin": "target_price_min",
    },
    "FIN_F_ForecFin.csv": {
        "StockCode": "code",
        "NumForecFinReport": "performance_forecast_revision_no",
        "AccPeriod": "period_end",
        "PubliDate": "source_available_date",
        "ForecFinReportType": "performance_forecast_type",
        "RatNetProfPareComp_Low": "forecast_parent_profit_growth_low",
        "RatNetProfPareComp_Hig": "forecast_parent_profit_growth_high",
        "EPS_Low": "performance_forecast_eps_low",
        "EPS_Hig": "performance_forecast_eps_high",
        "PriAudSitu": "performance_forecast_audit_status",
    },
    "FIN_F_QuiTraFin.csv": {
        "StockCode": "code",
        "NumQuiTraFinReport": "quick_report_revision_no",
        "AccPeriod": "period_end",
        "PubliDate": "source_available_date",
        "TotOpeReve": "quick_report_revenue",
        "EPS": "quick_report_eps",
    },
    "CD_Dividend.csv": {
        "Stkcd": "code",
        "Finyear": "dividend_financial_year",
        "Ppdadt": "source_available_date",
        "Schedu": "dividend_schedule_status",
        "Rank": "dividend_plan_revision_no",
        "Ddadt": "dividend_implementation_announce_date",
        "Btperdiv": "dividend_per_share_pre_tax",
        "Regdt": "dividend_record_date",
        "Exdistdt": "dividend_ex_date",
        "Divdt": "dividend_payment_date",
    },
    "TRD_Cptl.csv": {
        "Stkcd": "code",
        "Disttyp": "distribution_type",
        "Exdistdt": "distribution_ex_date",
        "Annodt": "source_available_date",
        "Paydt": "distribution_payment_date",
        "Amount": "distribution_amount_per_share",
        "Roprc": "rights_offering_price",
        "Markettype": "market_type",
    },
    "LT_Dailyinfo.csv": {
        "Stkcd": "code",
        "Trddt": "date",
        "Tolstknva": "trade_flow_total_amount",
        "Toltrdtims": "trade_count",
        "Tolbuynva": "aggressive_buy_amount",
        "Tolbuytims": "aggressive_buy_count",
        "Tolsellnva": "aggressive_sell_amount",
        "Tolselltims": "aggressive_sell_count",
        "Peraccnva": "large_trade_amount_ratio",
        "PeraccBuynva": "large_trade_buy_amount_ratio",
        "PeraccSellnva": "large_trade_sell_amount_ratio",
    },
    "TSR_Stkstat.csv": {
        "Stkcd": "code",
        "Annctime": "source_available_date",
        "Type": "suspension_type",
        "Suspdate": "suspension_start_date",
        "Resmdate": "resume_date",
        "Timeperd": "suspension_duration_hours",
    },
    "SPT_Trdchg.csv": {
        "Stkcd": "code",
        "Chgtype": "special_treatment_type",
        "Annoudt": "source_available_date",
        "Execudt": "special_treatment_execute_date",
        "Chgreas": "special_treatment_reason_code",
    },
    "SPT_Company.csv": {
        "Stkcd": "code",
        "Listdt": "listing_date",
        "Curtrd": "current_trade_state",
        "Statco": "special_company_status",
        "Statdt": "source_available_date",
    },
}


DATE_FIELDS = {
    "date",
    "company_info_date",
    "listing_date",
    "period_end",
    "report_date",
    "forecast_end_date",
    "source_available_date",
    "available_date",
    "dividend_implementation_announce_date",
    "dividend_record_date",
    "dividend_ex_date",
    "dividend_payment_date",
    "distribution_ex_date",
    "distribution_payment_date",
    "suspension_start_date",
    "resume_date",
    "special_treatment_execute_date",
}
TEXT_FIELDS = {
    "code",
    "index_code",
    "name",
    "company_name",
    "industry_code",
    "industry_name",
    "legacy_industry_code",
    "legacy_industry_name",
    "detailed_industry_name",
    "detailed_industry_code",
    "citic_industry_code",
    "citic_industry_name",
    "province",
    "city",
    "main_business",
    "listing_state",
    "statement_type",
    "financial_source",
    "report_period_type",
    "report_id",
    "analyst_id",
    "institution_id",
    "standard_rating",
    "rating_change",
    "target_price_term",
    "performance_forecast_type",
    "performance_forecast_audit_status",
    "dividend_schedule_status",
    "distribution_type",
    "suspension_type",
    "special_treatment_type",
    "special_treatment_reason_code",
    "current_trade_state",
    "special_company_status",
}
FINANCIAL_FILES = {
    "FI_T1.csv",
    "FI_T5.csv",
    "FI_T8.csv",
    "FI_T9.csv",
    "FI_T10.csv",
    "FI_T11.csv",
    "FS_Combas.csv",
    "FS_Comins.csv",
    "FS_Comscfd.csv",
}
EVENT_FACTORS = {
    "performance_forecast_event",
    "quick_report_revision",
    "large_trade_net_buy_20",
    "suspension_risk_180",
    "limit_down_risk_60",
    "special_treatment_risk",
}
RAW_FACTOR_COLUMNS = {
    "market_cap_cny",
    "net_profit_ttm",
    "revenue_ttm",
    "earnings_yield_ttm",
    "book_to_price",
    "sales_to_price_ttm",
    "forward_earnings_yield",
    "dividend_yield_ttm",
    "payout_ratio",
    "dividend_growth",
    "roa",
    "roe_average_equity",
    "roic",
    "gross_margin_ttm",
    "operating_margin_ttm",
    "net_margin_ttm",
    "cash_to_profit_ttm",
    "ocf_to_total_liability",
    "equity_ratio",
    "leverage_quality",
    "roe_stability_8q",
    "earnings_stability_8q",
    "net_profit_growth_yoy",
    "revenue_growth_yoy",
    "asset_growth_yoy",
    "eps_growth_qoq",
    "momentum_5",
    "momentum_10",
    "momentum_20",
    "momentum_acceleration_5_20",
    "excess_momentum_20",
    "momentum_60_skip5",
    "momentum_120_skip5",
    "excess_momentum_60_skip5",
    "excess_momentum_120_skip5",
    "residual_momentum_120",
    "reversal_5",
    "trend_20_60",
    "price_position_120",
    "price_breakout_20",
    "amount_ratio_5_20",
    "amount_ratio_20_60",
    "turnover_20",
    "turnover_change_5_20",
    "volatility_20",
    "volatility_60",
    "downside_volatility_20",
    "downside_volatility_60",
    "max_drawdown_120",
    "beta_benchmark_120",
    "benchmark_corr_120",
    "idio_volatility_120",
    "sector_excess_mom_60",
    "sector_excess_mom_20",
    "sector_excess_amount_ratio_5_20",
    "price_volume_corr_20",
    "residual_momentum_20",
    "amihud_20",
    "liquidity_20",
    "turnover_stability_60",
    "suspension_risk_180",
    "limit_down_risk_60",
    "special_treatment_risk",
    "eps_revision_30d",
    "eps_revision_90d",
    "eps_revision_20d",
    "eps_revision_40d",
    "eps_revision_decay_20d",
    "eps_revision_decay_40d",
    "profit_revision_30d",
    "profit_revision_90d",
    "profit_revision_20d",
    "profit_revision_40d",
    "profit_revision_decay_20d",
    "profit_revision_decay_40d",
    "revenue_revision_90d",
    "forecast_dispersion_180d",
    "analyst_coverage_180d",
    "report_attention_change_90d",
    "report_attention_change_20d",
    "report_attention_change_40d",
    "report_attention_decay_20d",
    "report_attention_decay_40d",
    "rating_score_180d",
    "rating_change_90d",
    "target_price_upside_180d",
    "target_price_upside_decay_20d",
    "target_price_upside_decay_40d",
    "performance_forecast_event",
    "quick_report_revision",
    "order_imbalance_20",
    "order_imbalance_5",
    "order_imbalance_10",
    "order_imbalance_decay_5d",
    "large_trade_net_buy_20",
}
FACTOR_DIRECTIONS = {
    "volatility_20": -1,
    "volatility_60": -1,
    "downside_volatility_20": -1,
    "downside_volatility_60": -1,
    "max_drawdown_120": -1,
    "beta_benchmark_120": -1,
    "benchmark_corr_120": -1,
    "idio_volatility_120": -1,
    "amihud_20": -1,
    "suspension_risk_180": -1,
    "limit_down_risk_60": -1,
    "special_treatment_risk": -1,
}

# These short-horizon factors are scored and audited independently but do not
# silently enter the established research composite. Their 20-day evidence is
# written to the factor output for a later strategy skill.
DIAGNOSTIC_FACTORS_20D = {
    "momentum_5",
    "momentum_10",
    "momentum_acceleration_5_20",
    "excess_momentum_20",
    "sector_excess_mom_20",
    "sector_excess_amount_ratio_5_20",
    "price_volume_corr_20",
    "residual_momentum_20",
    "price_breakout_20",
    "amount_ratio_5_20",
    "turnover_change_5_20",
    "volatility_20",
    "downside_volatility_20",
    "order_imbalance_5",
    "order_imbalance_10",
    "order_imbalance_decay_5d",
    "eps_revision_20d",
    "eps_revision_40d",
    "eps_revision_decay_20d",
    "eps_revision_decay_40d",
    "profit_revision_20d",
    "profit_revision_40d",
    "profit_revision_decay_20d",
    "profit_revision_decay_40d",
    "report_attention_change_20d",
    "report_attention_change_40d",
    "report_attention_decay_20d",
    "report_attention_decay_40d",
    "target_price_upside_decay_20d",
    "target_price_upside_decay_40d",
}

# No diagnostic factor is allowed into the formal competition Alpha until it
# passes the family-wide BH-FDR gate and an independent/nested walk-forward
# check.  Candidates remain fully scored and reported for research.
ALPHA_20D_DIAGNOSTIC_WEIGHTS: dict[str, float] = {}
BASE_ALPHA_20D_WEIGHT = 1.0 - sum(ALPHA_20D_DIAGNOSTIC_WEIGHTS.values())


@dataclass(frozen=True)
class FactorConfig:
    min_sector_size: int = 4
    min_factor_sector_coverage: float = 0.60
    min_group_coverage: float = 0.50
    confidence_threshold: float = 0.65
    market_cap_unit_multiplier: float = 1000.0
    market_cap_ratio_low: float = 0.50
    market_cap_ratio_high: float = 2.00
    benchmark_min_overlap: float = 0.98
    index_return_tolerance: float = 1e-5
    technical_min_window_ratio: float = 0.80
    financial_max_age_days: int = 200
    annual_max_age_days: int = 550
    analyst_consensus_days: int = 180
    analyst_min_reports: int = 3
    analyst_min_institutions: int = 2
    event_decay_days: float = 60.0
    shrink_prior: float = 5.0


GROUP_WEIGHTS = {
    SECTOR_FINANCE: {
        "valuation": 0.20,
        "profitability_quality": 0.25,
        "growth": 0.10,
        "shareholder_return": 0.15,
        "technical": 0.10,
        "sentiment": 0.10,
        "risk_liquidity": 0.10,
    },
    SECTOR_CONSUMER: {
        "valuation": 0.10,
        "profitability_quality": 0.25,
        "growth": 0.15,
        "shareholder_return": 0.10,
        "technical": 0.15,
        "sentiment": 0.15,
        "risk_liquidity": 0.10,
    },
    SECTOR_ENERGY: {
        "valuation": 0.10,
        "profitability_quality": 0.20,
        "growth": 0.20,
        "shareholder_return": 0.05,
        "technical": 0.15,
        "sentiment": 0.20,
        "risk_liquidity": 0.10,
    },
    SECTOR_TECH: {
        "valuation": 0.05,
        "profitability_quality": 0.20,
        "growth": 0.25,
        "shareholder_return": 0.00,
        "technical": 0.20,
        "sentiment": 0.20,
        "risk_liquidity": 0.10,
    },
    SECTOR_CYCLICAL: {
        "valuation": 0.20,
        "profitability_quality": 0.15,
        "growth": 0.05,
        "shareholder_return": 0.15,
        "technical": 0.15,
        "sentiment": 0.15,
        "risk_liquidity": 0.15,
    },
    SECTOR_MANUFACTURING: {
        "valuation": 0.15,
        "profitability_quality": 0.25,
        "growth": 0.15,
        "shareholder_return": 0.05,
        "technical": 0.15,
        "sentiment": 0.15,
        "risk_liquidity": 0.10,
    },
}


SECTOR_FACTOR_WEIGHTS = {
    SECTOR_FINANCE: {
        "valuation": {
            "book_to_price": 0.45,
            "earnings_yield_ttm": 0.35,
            "forward_earnings_yield": 0.20,
        },
        "profitability_quality": {
            "roe_average_equity": 0.35,
            "roa": 0.15,
            "roe_stability_8q": 0.20,
            "earnings_stability_8q": 0.20,
            "equity_ratio": 0.10,
        },
        "growth": {
            "net_profit_growth_yoy": 0.50,
            "eps_growth_qoq": 0.20,
            "asset_growth_yoy": 0.30,
        },
        "shareholder_return": {
            "dividend_yield_ttm": 0.60,
            "payout_ratio": 0.20,
            "dividend_growth": 0.20,
        },
        "technical": {
            "momentum_60_skip5": 0.40,
            "trend_20_60": 0.30,
            "reversal_5": 0.15,
            "price_position_120": 0.15,
        },
        "sentiment": {
            "eps_revision_90d": 0.30,
            "profit_revision_90d": 0.25,
            "rating_bundle": 0.20,
            "target_price_upside_180d": 0.15,
            "report_attention_change_90d": 0.10,
        },
        "risk_liquidity": {
            "volatility_60": 0.25,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.20,
            "liquidity_20": 0.15,
            "event_risk": 0.15,
        },
    },
    SECTOR_CONSUMER: {
        "valuation": {
            "earnings_yield_ttm": 0.35,
            "book_to_price": 0.20,
            "sales_to_price_ttm": 0.25,
            "forward_earnings_yield": 0.20,
        },
        "profitability_quality": {
            "roe_average_equity": 0.25,
            "roic": 0.20,
            "gross_margin_ttm": 0.20,
            "cash_to_profit_ttm": 0.20,
            "earnings_stability_8q": 0.15,
        },
        "growth": {
            "revenue_growth_yoy": 0.40,
            "net_profit_growth_yoy": 0.40,
            "eps_growth_qoq": 0.20,
        },
        "shareholder_return": {
            "dividend_yield_ttm": 0.50,
            "payout_ratio": 0.25,
            "dividend_growth": 0.25,
        },
        "technical": {
            "momentum_bundle": 0.45,
            "trend_20_60": 0.25,
            "reversal_5": 0.10,
            "price_position_120": 0.10,
            "amount_ratio_20_60": 0.10,
        },
        "sentiment": {
            "earnings_revision_bundle": 0.40,
            "rating_score_180d": 0.20,
            "target_price_upside_180d": 0.20,
            "report_attention_change_90d": 0.10,
            "order_flow_bundle": 0.10,
        },
        "risk_liquidity": {
            "downside_volatility_60": 0.25,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.20,
            "liquidity_20": 0.15,
            "event_risk": 0.15,
        },
    },
    SECTOR_ENERGY: {
        "valuation": {
            "earnings_yield_ttm": 0.30,
            "book_to_price": 0.20,
            "sales_to_price_ttm": 0.20,
            "forward_earnings_yield": 0.30,
        },
        "profitability_quality": {
            "roic": 0.25,
            "roe_average_equity": 0.20,
            "operating_margin_ttm": 0.15,
            "cash_to_profit_ttm": 0.20,
            "ocf_to_total_liability": 0.20,
        },
        "growth": {
            "revenue_growth_yoy": 0.35,
            "net_profit_growth_yoy": 0.40,
            "asset_growth_yoy": 0.15,
            "eps_growth_qoq": 0.10,
        },
        "shareholder_return": {
            "dividend_yield_ttm": 0.60,
            "dividend_growth": 0.40,
        },
        "technical": {
            "momentum_bundle": 0.50,
            "trend_20_60": 0.20,
            "price_position_120": 0.10,
            "amount_ratio_20_60": 0.10,
            "reversal_5": 0.10,
        },
        "sentiment": {
            "earnings_revision_bundle": 0.45,
            "rating_score_180d": 0.15,
            "target_price_upside_180d": 0.15,
            "performance_forecast_event": 0.15,
            "order_flow_bundle": 0.10,
        },
        "risk_liquidity": {
            "volatility_60": 0.20,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.20,
            "amihud_20": 0.15,
            "leverage_event_bundle": 0.20,
        },
    },
    SECTOR_TECH: {
        "valuation": {
            "forward_earnings_yield": 0.45,
            "earnings_yield_ttm": 0.25,
            "book_to_price": 0.15,
            "sales_to_price_ttm": 0.15,
        },
        "profitability_quality": {
            "roic": 0.25,
            "roe_average_equity": 0.20,
            "gross_margin_ttm": 0.20,
            "operating_margin_ttm": 0.15,
            "cash_to_profit_ttm": 0.20,
        },
        "growth": {
            "revenue_growth_yoy": 0.35,
            "net_profit_growth_yoy": 0.35,
            "asset_growth_yoy": 0.15,
            "eps_growth_qoq": 0.15,
        },
        "shareholder_return": {},
        "technical": {
            "momentum_bundle": 0.50,
            "trend_20_60": 0.20,
            "price_position_120": 0.10,
            "amount_ratio_20_60": 0.10,
            "reversal_5": 0.10,
        },
        "sentiment": {
            "earnings_revision_bundle": 0.45,
            "rating_score_180d": 0.15,
            "target_price_upside_180d": 0.15,
            "report_attention_change_90d": 0.10,
            "performance_forecast_event": 0.05,
            "order_flow_bundle": 0.10,
        },
        "risk_liquidity": {
            "volatility_60": 0.20,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.25,
            "liquidity_20": 0.15,
            "event_risk": 0.15,
        },
    },
    SECTOR_CYCLICAL: {
        "valuation": {
            "earnings_yield_ttm": 0.35,
            "book_to_price": 0.30,
            "sales_to_price_ttm": 0.15,
            "forward_earnings_yield": 0.20,
        },
        "profitability_quality": {
            "roic": 0.20,
            "roe_average_equity": 0.15,
            "operating_margin_ttm": 0.20,
            "cash_to_profit_ttm": 0.25,
            "ocf_to_total_liability": 0.20,
        },
        "growth": {
            "revenue_growth_yoy": 0.35,
            "net_profit_growth_yoy": 0.35,
            "asset_growth_yoy": 0.30,
        },
        "shareholder_return": {
            "dividend_yield_ttm": 0.50,
            "payout_ratio": 0.25,
            "dividend_growth": 0.25,
        },
        "technical": {
            "momentum_bundle": 0.50,
            "trend_20_60": 0.20,
            "price_position_120": 0.10,
            "amount_ratio_20_60": 0.10,
            "reversal_5": 0.10,
        },
        "sentiment": {
            "earnings_revision_bundle": 0.30,
            "rating_score_180d": 0.15,
            "target_price_upside_180d": 0.15,
            "performance_forecast_event": 0.15,
            "order_flow_bundle": 0.25,
        },
        "risk_liquidity": {
            "downside_volatility_60": 0.20,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.15,
            "amihud_20": 0.15,
            "leverage_quality": 0.15,
            "event_risk": 0.10,
        },
    },
    SECTOR_MANUFACTURING: {
        "valuation": {
            "earnings_yield_ttm": 0.30,
            "book_to_price": 0.25,
            "sales_to_price_ttm": 0.25,
            "forward_earnings_yield": 0.20,
        },
        "profitability_quality": {
            "roic": 0.25,
            "roe_average_equity": 0.20,
            "operating_margin_ttm": 0.15,
            "cash_to_profit_ttm": 0.20,
            "ocf_to_total_liability": 0.20,
        },
        "growth": {
            "revenue_growth_yoy": 0.35,
            "net_profit_growth_yoy": 0.40,
            "asset_growth_yoy": 0.15,
            "eps_growth_qoq": 0.10,
        },
        "shareholder_return": {
            "dividend_yield_ttm": 0.60,
            "dividend_growth": 0.40,
        },
        "technical": {
            "momentum_bundle": 0.45,
            "trend_20_60": 0.20,
            "price_position_120": 0.10,
            "amount_ratio_20_60": 0.15,
            "reversal_5": 0.10,
        },
        "sentiment": {
            "earnings_revision_bundle": 0.40,
            "rating_score_180d": 0.15,
            "target_price_upside_180d": 0.15,
            "performance_forecast_event": 0.10,
            "order_flow_bundle": 0.20,
        },
        "risk_liquidity": {
            "volatility_60": 0.20,
            "max_drawdown_120": 0.25,
            "idio_volatility_120": 0.15,
            "amihud_20": 0.15,
            "leverage_quality": 0.15,
            "event_risk": 0.10,
        },
    },
}


FACTOR_ALIASES = {
    "momentum_bundle": {
        "momentum_60_skip5": 0.25,
        "momentum_120_skip5": 0.25,
        "excess_momentum_60_skip5": 0.15,
        "excess_momentum_120_skip5": 0.15,
        "residual_momentum_120": 0.20,
    },
    "earnings_revision_bundle": {
        "eps_revision_90d": 0.40,
        "profit_revision_90d": 0.35,
        "revenue_revision_90d": 0.25,
    },
    "rating_bundle": {
        "rating_score_180d": 0.60,
        "rating_change_90d": 0.40,
    },
    "order_flow_bundle": {
        "order_imbalance_20": 0.50,
        "large_trade_net_buy_20": 0.50,
    },
    "event_risk": {
        "suspension_risk_180": 0.34,
        "limit_down_risk_60": 0.33,
        "special_treatment_risk": 0.33,
    },
    "leverage_event_bundle": {
        "leverage_quality": 0.50,
        "suspension_risk_180": 0.17,
        "limit_down_risk_60": 0.165,
        "special_treatment_risk": 0.165,
    },
}


COMMON_GROUP_WEIGHTS = {
    "technical": 0.45,
    "risk_liquidity": 0.35,
    "sentiment": 0.20,
}
COMMON_FACTOR_WEIGHTS = {
    "technical": {
        "momentum_60_skip5": 0.175,
        "momentum_120_skip5": 0.175,
        "excess_momentum_60_skip5": 0.125,
        "excess_momentum_120_skip5": 0.125,
        "residual_momentum_120": 0.15,
        "trend_20_60": 0.10,
        "reversal_5": 0.05,
        "price_position_120": 0.05,
        "amount_ratio_20_60": 0.05,
    },
    "risk_liquidity": {
        "volatility_60": 0.20,
        "downside_volatility_60": 0.15,
        "max_drawdown_120": 0.20,
        "idio_volatility_120": 0.20,
        "liquidity_20": 0.10,
        "amihud_20": 0.05,
        "suspension_risk_180": 0.034,
        "limit_down_risk_60": 0.033,
        "special_treatment_risk": 0.033,
    },
    "sentiment": {
        "eps_revision_90d": 0.30,
        "rating_score_180d": 0.12,
        "rating_change_90d": 0.08,
        "target_price_upside_180d": 0.15,
        "report_attention_change_90d": 0.15,
        "order_imbalance_20": 0.10,
        "large_trade_net_buy_20": 0.10,
    },
}


def _deep_merge_field_map(
    override: Mapping[str, Mapping[str, str]] | None,
) -> dict[str, dict[str, str]]:
    merged = {filename: dict(mapping) for filename, mapping in DEFAULT_FIELD_MAP.items()}
    if override:
        for filename, mapping in override.items():
            merged.setdefault(filename, {}).update(dict(mapping))
    return merged


def _six_digit_code(values: pd.Series) -> pd.Series:
    extracted = values.astype("string").str.extract(r"(\d+)", expand=False)
    return extracted.str[-6:].str.zfill(6)


def _read_csv_strings(path: Path) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            frame = pd.read_csv(path, dtype="string", encoding=encoding, low_memory=False)
            # Some competition CSVs were previously saved as UTF-8 after their
            # Chinese text had already been decoded as Latin-1. Repair only
            # strings that contain strong mojibake markers; leave valid text intact.
            markers = ("锛", "鈹", "鏁版嵁", "绉戞妧", "瀹佸痉", "闀挎睙", "娑堣垂")

            def repair(value):
                if value is pd.NA or not isinstance(value, str) or not any(m in value for m in markers):
                    return value
                try:
                    return value.encode("gbk").decode("utf-8")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    return value

            for column in frame.select_dtypes(include=["string", "object"]):
                frame[column] = frame[column].map(repair).astype("string")
            return frame
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"cannot decode CSV {path}: {last_error}")


def _normalise_source(
    raw: pd.DataFrame, mapping: Mapping[str, str], filename: str
) -> pd.DataFrame:
    available = {source: target for source, target in mapping.items() if source in raw}
    if not available:
        return pd.DataFrame()
    duplicate_targets = pd.Series(list(available.values())).duplicated()
    if duplicate_targets.any():
        duplicates = pd.Series(list(available.values()))[duplicate_targets].tolist()
        raise ValueError(f"{filename} maps multiple source columns to {duplicates}")
    frame = raw[list(available)].rename(columns=available).copy()
    if "code" in frame:
        frame["code"] = _six_digit_code(frame["code"])
    if "index_code" in frame:
        frame["index_code"] = _six_digit_code(frame["index_code"])
    for column in frame.columns:
        if column in DATE_FIELDS:
            frame[column] = pd.to_datetime(frame[column], errors="coerce")
        elif column not in TEXT_FIELDS:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def _load_one(
    path: Path, filename: str, field_maps: Mapping[str, Mapping[str, str]]
) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return _normalise_source(_read_csv_strings(path), field_maps[filename], filename)


def load_and_validate_sources(
    data_dir: Path,
    *,
    field_map: Mapping[str, Mapping[str, str]] | None = None,
    sector_map: Mapping[str, str] | None = None,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, dict, dict[str, dict[str, str]]]:
    """Load canonical source frames and enforce the official-pool data contract."""
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        raise ValueError(f"factor data directory does not exist: {data_dir}")

    maps = _deep_merge_field_map(field_map)
    universe_path = data_dir / "TRD_Co.csv"
    if not universe_path.is_file():
        raise ValueError(f"required universe source does not exist: {universe_path}")
    universe = _load_one(universe_path, "TRD_Co.csv", maps)
    if universe.empty or {"code", "name"} - set(universe):
        raise ValueError("TRD_Co.csv must provide code and name")
    universe = universe.dropna(subset=["code"]).copy()
    if universe["code"].duplicated().any():
        raise ValueError("TRD_Co.csv contains duplicate stock codes")
    if len(universe) != 49:
        raise ValueError(f"official universe must contain 49 stocks, found {len(universe)}")
    if not universe["code"].str.fullmatch(r"\d{6}").all():
        raise ValueError("all stock codes must be six-digit strings")

    configured_sectors = dict(DEFAULT_SECTOR_MAP)
    if sector_map:
        configured_sectors.update({_six_digit_code(pd.Series([key])).iloc[0]: value for key, value in sector_map.items()})
    missing_sectors = sorted(set(universe["code"]) - set(configured_sectors))
    if missing_sectors:
        raise ValueError(f"sector mapping is missing official codes: {missing_sectors}")
    universe["sector"] = universe["code"].map(configured_sectors)
    expected_sectors = set(GROUP_WEIGHTS)
    unknown_sectors = sorted(set(universe["sector"]) - expected_sectors)
    if unknown_sectors:
        raise ValueError(f"unsupported sectors in sector_map: {unknown_sectors}")
    if set(universe["code"]) != set(DEFAULT_SECTOR_MAP):
        missing = sorted(set(DEFAULT_SECTOR_MAP) - set(universe["code"]))
        extra = sorted(set(universe["code"]) - set(DEFAULT_SECTOR_MAP))
        raise ValueError(
            "TRD_Co.csv differs from the designed 49-stock pool; "
            f"missing={missing}, extra={extra}"
        )

    sources: dict[str, pd.DataFrame] = {}
    source_status: dict[str, dict] = {
        "TRD_Co.csv": {
            "exists": True,
            "rows": int(len(universe)),
            "canonical_fields": list(universe.columns),
            "role": "official_universe_and_company_master",
        }
    }
    for filename in maps:
        if filename == "TRD_Co.csv":
            continue
        path = data_dir / filename
        frame = _load_one(path, filename, maps)
        if "code" in frame:
            frame = frame[frame["code"].isin(set(universe["code"]))].copy()
        sources[filename] = frame
        source_status[filename] = {
            "exists": path.is_file(),
            "rows": int(len(frame)),
            "canonical_fields": list(frame.columns),
            "empty_is_valid_event_state": filename
            in {"SPT_Company.csv", "SPT_Trdchg.csv", "TSR_Stkstat.csv"},
        }

    for required in ("TRD_Dalyr.csv", "TRD_Index.csv", "TRD_Cptl.csv"):
        if sources.get(required, pd.DataFrame()).empty:
            raise ValueError(f"required source {required} is missing or empty")

    capital = sources["TRD_Cptl.csv"]
    required_capital = {
        "code",
        "distribution_type",
        "distribution_ex_date",
        "source_available_date",
        "distribution_amount_per_share",
    }
    missing_capital = sorted(required_capital - set(capital))
    if missing_capital:
        raise ValueError(f"TRD_Cptl.csv missing canonical fields: {missing_capital}")
    capital = capital.dropna(
        subset=[
            "code",
            "distribution_type",
            "source_available_date",
            "distribution_amount_per_share",
        ]
    ).copy()
    capital_key = [
        "code",
        "distribution_type",
        "distribution_ex_date",
        "source_available_date",
    ]
    if capital.duplicated(capital_key).any():
        raise ValueError(f"TRD_Cptl.csv contains duplicate keys: {capital_key}")
    if (capital["distribution_amount_per_share"] < 0).any():
        raise ValueError("TRD_Cptl.csv contains negative distribution amounts")
    sources["TRD_Cptl.csv"] = capital.sort_values(
        ["code", "source_available_date", "distribution_ex_date"]
    ).reset_index(drop=True)

    prices = sources["TRD_Dalyr.csv"]
    required_price = {
        "code",
        "date",
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "daily_amount",
        "daily_total_return",
        "adjusted_close_total_return",
        "total_market_value",
    }
    missing_price = sorted(required_price - set(prices))
    if missing_price:
        raise ValueError(f"TRD_Dalyr.csv missing canonical fields: {missing_price}")
    prices = prices.dropna(subset=["code", "date"]).copy()
    if prices.duplicated(["code", "date"]).any():
        raise ValueError("TRD_Dalyr.csv contains duplicate code + date keys")
    invalid_ohlc = (
        (prices["high_price"] < prices[["open_price", "close_price", "low_price"]].max(axis=1))
        | (prices["low_price"] > prices[["open_price", "close_price", "high_price"]].min(axis=1))
        | (prices[["open_price", "high_price", "low_price", "close_price"]] <= 0).any(axis=1)
    )
    if invalid_ohlc.any():
        raise ValueError(f"TRD_Dalyr.csv contains {int(invalid_ohlc.sum())} invalid OHLC rows")
    covered = set(prices["code"])
    if covered != set(universe["code"]):
        raise ValueError(
            "daily-price coverage must equal TRD_Co.csv; "
            f"missing={sorted(set(universe['code']) - covered)}"
        )
    sources["TRD_Dalyr.csv"] = prices.sort_values(["code", "date"]).reset_index(drop=True)

    audit = {
        "data_dir": str(data_dir.resolve()),
        "universe_source": str(universe_path.resolve()),
        "capital_distribution_source": str((data_dir / "TRD_Cptl.csv").resolve()),
        "universe_size": len(universe),
        "sector_counts": universe["sector"].value_counts().sort_index().to_dict(),
        "source_status": source_status,
    }
    return sources, universe.reset_index(drop=True), audit, maps


def _fallback_financial_date(period_end: pd.Series) -> pd.Series:
    month = period_end.dt.month
    days = np.select(
        [month.eq(3), month.eq(6), month.eq(9), month.eq(12)],
        [30, 60, 30, 120],
        default=120,
    )
    return period_end + pd.to_timedelta(days, unit="D")


def _map_to_next_trading_day(
    dates: pd.Series, trading_dates: pd.DatetimeIndex
) -> pd.Series:
    calendar = np.asarray(pd.DatetimeIndex(trading_dates).drop_duplicates().sort_values(), dtype="datetime64[ns]")
    result = np.full(len(dates), np.datetime64("NaT"), dtype="datetime64[ns]")
    valid = dates.notna().to_numpy()
    if valid.any() and len(calendar):
        values = dates[valid].to_numpy(dtype="datetime64[ns]")
        positions = np.searchsorted(calendar, values, side="right")
        in_range = positions < len(calendar)
        target = np.full(len(values), np.datetime64("NaT"), dtype="datetime64[ns]")
        target[in_range] = calendar[positions[in_range]]
        result[valid] = target
    return pd.Series(pd.to_datetime(result), index=dates.index)


def build_effective_dates(
    sources: Mapping[str, pd.DataFrame],
    trading_dates: pd.DatetimeIndex,
) -> tuple[dict[str, pd.DataFrame], dict]:
    """Attach conservative next-trading-day availability to PIT-sensitive data."""
    effective = {name: frame.copy() for name, frame in sources.items()}
    announcements = effective.get("IAR_Rept.csv", pd.DataFrame())
    if not announcements.empty:
        announcements = announcements.dropna(
            subset=["code", "period_end", "source_available_date"]
        )[["code", "period_end", "source_available_date"]].drop_duplicates()

    fallback_rows = 0
    financial_rows = 0
    for filename in FINANCIAL_FILES:
        frame = effective.get(filename, pd.DataFrame())
        if frame.empty:
            continue
        if "statement_type" in frame:
            frame = frame[frame["statement_type"].astype("string").str.upper().eq("A")].copy()
        if "financial_source" in frame:
            preferred = frame["financial_source"].astype("string").eq("0")
            if preferred.any():
                keys = ["code", "period_end"]
                preferred_keys = pd.MultiIndex.from_frame(frame.loc[preferred, keys])
                keys_index = pd.MultiIndex.from_frame(frame[keys])
                frame = frame[preferred | ~keys_index.isin(preferred_keys)].copy()
        if announcements.empty:
            frame["source_available_date"] = pd.NaT
        else:
            frame = frame.merge(
                announcements, on=["code", "period_end"], how="left", suffixes=("", "_iar")
            )
            if "source_available_date_iar" in frame:
                frame["source_available_date"] = frame["source_available_date_iar"]
                frame = frame.drop(columns=["source_available_date_iar"])
        frame["effective_date_fallback_flag"] = frame["source_available_date"].isna().astype(int)
        fallback_rows += int(frame["effective_date_fallback_flag"].sum())
        fallback_dates = _fallback_financial_date(frame["period_end"])
        frame["source_available_date"] = frame["source_available_date"].fillna(fallback_dates)
        frame["available_date"] = _map_to_next_trading_day(
            frame["source_available_date"], trading_dates
        )
        financial_rows += len(frame)
        effective[filename] = frame.sort_values(
            ["code", "period_end", "available_date"]
        ).reset_index(drop=True)

    for filename, frame in list(effective.items()):
        if filename in FINANCIAL_FILES or frame.empty:
            continue
        if "source_available_date" in frame:
            frame["available_date"] = _map_to_next_trading_day(
                frame["source_available_date"], trading_dates
            )
            effective[filename] = frame

    return effective, {
        "financial_rows": int(financial_rows),
        "financial_effective_date_fallback_rows": int(fallback_rows),
        "announcement_rows": int(len(announcements)),
        "event_effective_rule": "strictly next trading day after source_available_date",
    }


def filter_sources_as_of(
    sources: Mapping[str, pd.DataFrame],
    formation_date: pd.Timestamp,
) -> tuple[dict[str, pd.DataFrame], dict]:
    """Physically remove rows that were not observable at the formation date."""
    formation_date = pd.Timestamp(formation_date).normalize()
    filtered_sources: dict[str, pd.DataFrame] = {}
    table_audit: dict[str, dict] = {}
    for filename, frame in sources.items():
        current = frame.copy()
        control_column = (
            "available_date"
            if "available_date" in current
            else "date"
            if "date" in current
            else "company_info_date"
            if "company_info_date" in current
            else None
        )
        if control_column is None:
            filtered_sources[filename] = current
            table_audit[filename] = {
                "control_column": None,
                "input_rows": int(len(current)),
                "used_rows": int(len(current)),
                "future_rows_excluded": 0,
                "undated_rows_excluded": 0,
                "max_used_date": None,
                "passed": True,
                "rule": "non-temporal source",
            }
            continue

        control_dates = pd.to_datetime(current[control_column], errors="coerce")
        observable = control_dates.notna() & (control_dates <= formation_date)
        future_rows = control_dates.notna() & (control_dates > formation_date)
        undated_rows = control_dates.isna()
        filtered = current.loc[observable].copy()
        used_dates = control_dates.loc[observable]
        max_used_date = used_dates.max() if len(used_dates) else pd.NaT
        passed = bool(pd.isna(max_used_date) or max_used_date <= formation_date)
        filtered_sources[filename] = filtered
        table_audit[filename] = {
            "control_column": control_column,
            "input_rows": int(len(current)),
            "used_rows": int(len(filtered)),
            "future_rows_excluded": int(future_rows.sum()),
            "undated_rows_excluded": int(undated_rows.sum()),
            "max_used_date": (
                max_used_date.date().isoformat()
                if pd.notna(max_used_date)
                else None
            ),
            "passed": passed,
            "rule": f"{control_column} <= formation_date",
        }

    controlled_checks = [
        detail["passed"]
        for detail in table_audit.values()
        if detail["control_column"] is not None
    ]
    return filtered_sources, {
        "formation_date": formation_date.date().isoformat(),
        "passed": bool(controlled_checks and all(controlled_checks)),
        "tables": table_audit,
        "future_rows_excluded": int(
            sum(detail["future_rows_excluded"] for detail in table_audit.values())
        ),
        "undated_rows_excluded": int(
            sum(detail["undated_rows_excluded"] for detail in table_audit.values())
        ),
    }


def _max_drawdown(returns: pd.Series) -> float:
    clean = pd.to_numeric(returns, errors="coerce").dropna()
    if clean.empty:
        return np.nan
    equity = (1.0 + clean).cumprod()
    return float((1.0 - equity / equity.cummax()).max())


def _momentum(prices: pd.Series, start_lag: int, end_lag: int = 0) -> float:
    values = pd.to_numeric(prices, errors="coerce").dropna()
    if len(values) <= start_lag:
        return np.nan
    end = values.iloc[-1 - end_lag]
    start = values.iloc[-1 - start_lag]
    return float(end / start - 1.0) if start and np.isfinite(start) else np.nan


def _sym_change(new: float, old: float, eps: float = 1e-12) -> float:
    if not np.isfinite(new) or not np.isfinite(old):
        return np.nan
    return float(2.0 * (new - old) / (abs(new) + abs(old) + eps))


def _benchmark_validation(
    frame: pd.DataFrame,
    stock_dates: pd.DatetimeIndex,
    config: FactorConfig,
) -> dict:
    if frame.duplicated(["index_code", "date"]).any():
        raise ValueError("TRD_Index.csv contains duplicate index_code + date keys")
    invalid_ohlc = (
        (frame["index_high"] < frame[["index_open", "index_close", "index_low"]].max(axis=1))
        | (frame["index_low"] > frame[["index_open", "index_close", "index_high"]].min(axis=1))
        | (frame[["index_open", "index_high", "index_low", "index_close"]] <= 0).any(axis=1)
    )
    if invalid_ohlc.any():
        raise ValueError(f"TRD_Index.csv contains {int(invalid_ohlc.sum())} invalid OHLC rows")
    if frame["index_return"].isna().any():
        raise ValueError("TRD_Index.csv contains missing index returns")
    implied = frame.sort_values("date")["index_close"].pct_change()
    difference = (frame.sort_values("date")["index_return"] - implied).abs().dropna()
    max_difference = float(difference.max()) if len(difference) else 0.0
    if max_difference > config.index_return_tolerance:
        raise ValueError(
            "index_return is inconsistent with index_close.pct_change(): "
            f"max difference {max_difference:.8g}"
        )
    index_dates = pd.DatetimeIndex(frame["date"].dropna().unique())
    overlap = len(index_dates.intersection(stock_dates)) / max(1, len(stock_dates))
    if overlap < config.benchmark_min_overlap:
        raise ValueError(
            f"benchmark/stock trading-date overlap {overlap:.2%} is below "
            f"{config.benchmark_min_overlap:.2%}"
        )
    return {
        "unique_index_date": True,
        "valid_ohlc": True,
        "return_complete": True,
        "max_return_close_difference": max_difference,
        "trading_date_overlap": overlap,
    }


def compute_benchmark_context(
    sources: Mapping[str, pd.DataFrame],
    prices: pd.DataFrame,
    formation_date: pd.Timestamp,
    benchmark_code: str,
    benchmark_fallback: Literal["error", "pool_loo"],
    config: FactorConfig,
) -> dict:
    benchmark_code = _six_digit_code(pd.Series([benchmark_code])).iloc[0]
    history = prices[prices["date"] <= formation_date].copy()
    stock_dates = pd.DatetimeIndex(history["date"].dropna().unique())
    index = sources["TRD_Index.csv"]
    chosen = index[
        (index["index_code"] == benchmark_code) & (index["date"] <= formation_date)
    ].sort_values("date")
    fallback_used = False
    validation: dict
    per_code: dict[str, pd.Series] = {}
    if chosen.empty:
        if benchmark_fallback != "pool_loo":
            raise ValueError(
                f"benchmark {benchmark_code} is unavailable; set benchmark_fallback='pool_loo' "
                "to authorize an explicit fallback"
            )
        fallback_used = True
    else:
        validation = _benchmark_validation(chosen, stock_dates, config)

    if fallback_used:
        pivot = history.pivot(index="date", columns="code", values="daily_total_return").sort_index()
        for code in pivot:
            per_code[code] = pivot.drop(columns=[code]).mean(axis=1, skipna=True).rename("benchmark_return")
        benchmark_series = pivot.mean(axis=1, skipna=True).rename("benchmark_return")
        benchmark_close = (1.0 + benchmark_series.fillna(0.0)).cumprod()
        validation = {
            "unique_index_date": True,
            "valid_ohlc": None,
            "return_complete": not benchmark_series.isna().any(),
            "max_return_close_difference": 0.0,
            "trading_date_overlap": 1.0,
            "fallback_authorized": True,
        }
        effective_code = "POOL_LOO"
    else:
        benchmark_series = chosen.set_index("date")["index_return"].astype(float).sort_index()
        benchmark_close = chosen.set_index("date")["index_close"].astype(float).sort_index()
        per_code = {code: benchmark_series for code in history["code"].unique()}
        effective_code = benchmark_code

    momentum_20 = _momentum(benchmark_close, 20)
    momentum_60 = _momentum(benchmark_close, 60)
    volatility_20 = (
        float(benchmark_series.tail(20).std(ddof=0) * math.sqrt(252))
        if benchmark_series.tail(20).notna().sum() >= 16
        else np.nan
    )
    drawdown_120 = _max_drawdown(benchmark_series.tail(120))
    if np.isfinite(momentum_60) and np.isfinite(volatility_20):
        if momentum_60 > 0 and drawdown_120 < 0.10:
            regime = "risk_on"
        elif momentum_60 < 0 and (drawdown_120 > 0.15 or volatility_20 > 0.25):
            regime = "risk_off"
        else:
            regime = "neutral"
    else:
        regime = "neutral"
    return {
        "requested_code": benchmark_code,
        "benchmark_code": effective_code,
        "fallback_used": fallback_used,
        "series": benchmark_series,
        "close": benchmark_close,
        "series_by_code": per_code,
        "benchmark_return": float(benchmark_series.dropna().iloc[-1]),
        "benchmark_momentum_20": momentum_20,
        "benchmark_momentum_60": momentum_60,
        "benchmark_volatility_20": volatility_20,
        "benchmark_drawdown_120": drawdown_120,
        "market_regime": regime,
        "validation": validation,
    }


def load_benchmark_returns(
    data_dir: Path,
    benchmark_code: str = "000300",
    *,
    field_map: Mapping[str, Mapping[str, str]] | None = None,
) -> pd.DataFrame:
    """Load explicit index OHLC and returns for the out-of-sample backtest."""
    maps = _deep_merge_field_map(field_map)
    frame = _load_one(Path(data_dir) / "TRD_Index.csv", "TRD_Index.csv", maps)
    code = _six_digit_code(pd.Series([benchmark_code])).iloc[0]
    selected = frame[frame["index_code"] == code].copy()
    if selected.empty:
        raise ValueError(f"benchmark {code} is unavailable in TRD_Index.csv")
    if selected.duplicated(["index_code", "date"]).any():
        raise ValueError("TRD_Index.csv contains duplicate index_code + date keys")
    if selected["index_return"].isna().any():
        raise ValueError(f"benchmark {code} contains missing returns")
    return selected[
        ["date", "index_open", "index_close", "index_return"]
    ].rename(
        columns={
            "index_open": "benchmark_open",
            "index_close": "benchmark_close",
            "index_return": "benchmark_return",
        }
    ).sort_values("date")


def load_workflow_price_data(
    data_dir: Path,
    *,
    sector_map: Mapping[str, str] | None = None,
    field_map: Mapping[str, Mapping[str, str]] | None = None,
) -> pd.DataFrame:
    """Build the shared workflow price schema from the canonical price truth."""
    maps = _deep_merge_field_map(field_map)
    universe = _load_one(Path(data_dir) / "TRD_Co.csv", "TRD_Co.csv", maps)
    if universe.empty:
        raise ValueError("TRD_Co.csv is required to build workflow price data")
    universe = universe.dropna(subset=["code"]).drop_duplicates("code", keep="last")
    configured_sectors = dict(DEFAULT_SECTOR_MAP)
    if sector_map:
        configured_sectors.update(
            {
                _six_digit_code(pd.Series([key])).iloc[0]: value
                for key, value in sector_map.items()
            }
        )
    universe["sector"] = universe["code"].map(configured_sectors)
    prices = _load_one(Path(data_dir) / "TRD_Dalyr.csv", "TRD_Dalyr.csv", maps)
    prices = prices[prices["code"].isin(set(universe["code"]))].copy()
    if prices.duplicated(["code", "date"]).any():
        raise ValueError("TRD_Dalyr.csv contains duplicate code + date keys")
    if set(prices["code"]) != set(universe["code"]):
        raise ValueError("TRD_Dalyr.csv does not cover the complete TRD_Co.csv pool")
    renamed = prices.rename(
        columns={
            "open_price": "open",
            "high_price": "high",
            "low_price": "low",
            "close_price": "close",
            "daily_volume": "volume",
            "daily_amount": "amount",
            "daily_total_return": "return",
            "adjusted_close_total_return": "adj_close",
            "previous_close": "pre_close",
            "close_change_ratio": "change_ratio",
            "limit_down_price": "limit_down",
            "limit_up_price": "limit_up",
        }
    )
    renamed = renamed.merge(
        universe[["code", "name", "sector"]],
        on="code",
        how="left",
        validate="many_to_one",
    )
    required = {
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
        "name",
        "sector",
    }
    missing = sorted(required - set(renamed))
    if missing:
        raise ValueError(f"TRD_Dalyr.csv cannot build workflow fields: {missing}")
    return renamed[sorted(required)].sort_values(["date", "code"]).reset_index(drop=True)


def _latest_pit(
    frame: pd.DataFrame,
    formation_date: pd.Timestamp,
    max_age_days: int | None = None,
) -> pd.DataFrame:
    if frame.empty or "available_date" not in frame:
        return pd.DataFrame()
    eligible = frame[
        frame["available_date"].notna() & (frame["available_date"] <= formation_date)
    ].copy()
    if eligible.empty:
        return eligible
    eligible = eligible.sort_values(["code", "period_end", "available_date"])
    eligible = eligible.drop_duplicates(["code", "period_end"], keep="last")
    eligible = eligible.sort_values(["code", "period_end", "available_date"])
    latest = eligible.groupby("code", as_index=False).tail(1).copy()
    latest["data_age_days"] = (formation_date - latest["available_date"]).dt.days
    if max_age_days is not None:
        latest = latest[latest["data_age_days"] <= max_age_days].copy()
    return latest


def _active_suspension_codes(
    suspensions: pd.DataFrame,
    formation_date: pd.Timestamp,
) -> set[str]:
    """Return suspensions knowable by and active on the formation date."""
    if suspensions.empty:
        return set()
    current = suspensions.copy()
    availability_column = (
        "source_available_date"
        if "source_available_date" in current
        else "available_date"
    )
    required = {"code", "suspension_start_date", availability_column}
    if not required.issubset(current.columns):
        return set()
    current = current[
        current[availability_column].notna()
        & (current[availability_column] <= formation_date)
        & current["suspension_start_date"].notna()
        & (current["suspension_start_date"] <= formation_date)
    ].copy()
    if "resume_date" in current:
        current = current[
            current["resume_date"].isna()
            | (current["resume_date"] > formation_date)
        ]
    return set(current["code"].dropna().astype("string"))


def build_pit_snapshot(
    effective_sources: Mapping[str, pd.DataFrame],
    universe: pd.DataFrame,
    formation_date: pd.Timestamp,
    suspension_source: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Construct one base row per stock using only formation-date information."""
    prices = effective_sources["TRD_Dalyr.csv"]
    history = prices[prices["date"] <= formation_date].copy()
    if history.empty:
        raise ValueError(f"no stock prices on or before formation date {formation_date.date()}")
    latest_price = history.sort_values(["code", "date"]).groupby("code", as_index=False).tail(1)
    missing_price = sorted(set(universe["code"]) - set(latest_price["code"]))
    if missing_price:
        raise ValueError(f"stocks without a formation-date price history: {missing_price}")
    snapshot = universe.merge(latest_price, on="code", how="left", validate="one_to_one")
    snapshot["latest_price_date"] = snapshot["date"]
    market_dates = pd.DatetimeIndex(history["date"].dropna().unique()).sort_values()
    formation_position = int(
        market_dates.searchsorted(formation_date, side="right") - 1
    )
    latest_positions = market_dates.searchsorted(
        pd.DatetimeIndex(snapshot["latest_price_date"]),
        side="left",
    )
    snapshot["price_staleness_trading_days"] = (
        formation_position - latest_positions
    ).clip(min=0)
    snapshot["formation_date_price_available"] = snapshot[
        "latest_price_date"
    ].eq(formation_date)
    active_suspensions = _active_suspension_codes(
        suspension_source
        if suspension_source is not None
        else effective_sources.get("TSR_Stkstat.csv", pd.DataFrame()),
        formation_date,
    )
    snapshot["current_suspension_flag"] = snapshot["code"].isin(
        active_suspensions
    )
    snapshot["unexplained_formation_price_missing"] = (
        ~snapshot["formation_date_price_available"]
        & ~snapshot["current_suspension_flag"]
    )
    snapshot["tradable_on_formation_date"] = (
        snapshot["formation_date_price_available"]
        & ~snapshot["current_suspension_flag"]
    )

    company = effective_sources.get("STK_LISTEDCOINFOANL.csv", pd.DataFrame())
    if not company.empty:
        company = company[
            company["company_info_date"].isna()
            | (company["company_info_date"] <= formation_date)
        ].copy()
        company = company.sort_values(["code", "company_info_date"]).groupby(
            "code", as_index=False
        ).tail(1)
        columns = [
            column
            for column in (
                "code",
                "detailed_industry_name",
                "detailed_industry_code",
                "listing_state",
            )
            if column in company
        ]
        snapshot = snapshot.merge(
            company[columns],
            on="code",
            how="left",
            validate="one_to_one",
            suffixes=("", "_listed"),
        )
        for column in ("detailed_industry_name", "detailed_industry_code", "listing_state"):
            listed_column = f"{column}_listed"
            if listed_column in snapshot:
                if column in snapshot:
                    snapshot[column] = snapshot[listed_column].fillna(snapshot[column])
                else:
                    snapshot[column] = snapshot[listed_column]
                snapshot = snapshot.drop(columns=listed_column)
    if "detailed_industry_name" not in snapshot:
        snapshot["detailed_industry_name"] = pd.NA
    snapshot = snapshot.rename(columns={"detailed_industry_name": "detailed_industry"})
    snapshot["formation_date"] = formation_date
    return snapshot.sort_values("code").reset_index(drop=True), {
        "price_history_max_date": history["date"].max().date().isoformat(),
        "formation_date_price_coverage": int(
            snapshot["formation_date_price_available"].sum()
        ),
        "max_price_staleness_trading_days": int(
            snapshot["price_staleness_trading_days"].max()
        ),
        "active_suspension_count": int(
            snapshot["current_suspension_flag"].sum()
        ),
        "active_suspension_codes": sorted(active_suspensions),
        "unexplained_formation_price_missing_count": int(
            snapshot["unexplained_formation_price_missing"].sum()
        ),
        "unexplained_formation_price_missing_codes": sorted(
            snapshot.loc[
                snapshot["unexplained_formation_price_missing"], "code"
            ].astype("string")
        ),
        "tradable_stock_count": int(snapshot["tradable_on_formation_date"].sum()),
        "base_rows": int(len(snapshot)),
        "unique_formation_code": not snapshot.duplicated(["formation_date", "code"]).any(),
    }


def compute_common_factors(
    prices: pd.DataFrame,
    base: pd.DataFrame,
    benchmark: Mapping,
    formation_date: pd.Timestamp,
    config: FactorConfig,
) -> pd.DataFrame:
    """Compute technical, benchmark-relative, risk and liquidity raw factors."""
    history = prices[prices["date"] <= formation_date].copy()
    sector_by_code = base.set_index("code")["sector"].to_dict()
    return_pivot = history.pivot(
        index="date", columns="code", values="daily_total_return"
    ).sort_index()
    sector_members: dict[str, list[str]] = {}
    for code, sector in sector_by_code.items():
        sector_members.setdefault(sector, []).append(code)

    rows: list[dict] = []
    for code, group in history.groupby("code", sort=True):
        group = group.sort_values("date")
        adjusted = pd.to_numeric(
            group["adjusted_close_total_return"], errors="coerce"
        )
        returns = pd.to_numeric(group["daily_total_return"], errors="coerce")
        amount = pd.to_numeric(group["daily_amount"], errors="coerce")
        float_value = pd.to_numeric(group.get("float_market_value"), errors="coerce")
        current = group.iloc[-1]

        def enough(series: pd.Series, window: int) -> bool:
            return len(series.tail(window)) >= math.ceil(window * config.technical_min_window_ratio) and (
                series.tail(window).notna().sum()
                >= math.ceil(window * config.technical_min_window_ratio)
            )

        momentum_5 = _momentum(adjusted, 5) if enough(adjusted, 6) else np.nan
        momentum_10 = _momentum(adjusted, 10) if enough(adjusted, 11) else np.nan
        momentum_20 = _momentum(adjusted, 20) if enough(adjusted, 21) else np.nan
        momentum_acceleration = (
            momentum_5 - momentum_20
            if np.isfinite(momentum_5) and np.isfinite(momentum_20)
            else np.nan
        )
        momentum_60_skip5 = _momentum(adjusted, 60, 5) if enough(adjusted, 61) else np.nan
        momentum_120_skip5 = _momentum(adjusted, 120, 5) if enough(adjusted, 121) else np.nan
        reversal_5 = -_momentum(adjusted, 5) if enough(adjusted, 6) else np.nan
        ma20 = adjusted.tail(20).mean()
        ma60 = adjusted.tail(60).mean()
        trend = float(ma20 / ma60 - 1.0) if enough(adjusted, 60) and ma60 else np.nan
        window_120 = adjusted.tail(120).dropna()
        if len(window_120) >= 96 and window_120.max() > window_120.min():
            price_position = float(
                (window_120.iloc[-1] - window_120.min())
                / (window_120.max() - window_120.min())
            )
        else:
            price_position = np.nan
        previous_20 = adjusted.iloc[:-1].tail(20).dropna()
        price_breakout_20 = (
            float(adjusted.iloc[-1] / previous_20.max() - 1.0)
            if len(previous_20) >= 16
            and previous_20.max() > 0
            and pd.notna(adjusted.iloc[-1])
            else np.nan
        )
        amount_5 = amount.tail(5).mean()
        amount_20 = amount.tail(20).mean()
        amount_60 = amount.tail(60).mean()
        amount_ratio_5_20 = (
            float(amount_5 / amount_20 - 1.0)
            if enough(amount, 20)
            and amount_20
            and np.isfinite(amount_20)
            else np.nan
        )
        amount_ratio = (
            float(amount_20 / amount_60 - 1.0)
            if enough(amount, 60) and amount_60 and np.isfinite(amount_60)
            else np.nan
        )
        amount_change_20 = np.log1p(amount.clip(lower=0)).diff().tail(20)
        price_volume_pair = pd.concat(
            [
                returns.tail(20).rename("return"),
                amount_change_20.rename("amount_change"),
            ],
            axis=1,
        ).dropna()
        price_volume_corr_20 = (
            float(price_volume_pair["return"].corr(
                price_volume_pair["amount_change"]
            ))
            if len(price_volume_pair) >= 16
            and price_volume_pair["return"].std(ddof=0) > 0
            and price_volume_pair["amount_change"].std(ddof=0) > 0
            else np.nan
        )
        turnover_series = amount / (float_value * config.market_cap_unit_multiplier)
        turnover_20 = (
            float(turnover_series.tail(20).mean())
            if enough(turnover_series, 20)
            else np.nan
        )
        turnover_5 = turnover_series.tail(5).mean()
        turnover_change_5_20 = (
            float(turnover_5 / turnover_20 - 1.0)
            if np.isfinite(turnover_20) and turnover_20 > 0
            else np.nan
        )
        volatility_20 = (
            float(returns.tail(20).std(ddof=0) * math.sqrt(252))
            if enough(returns, 20)
            else np.nan
        )
        volatility = (
            float(returns.tail(60).std(ddof=0) * math.sqrt(252))
            if enough(returns, 60)
            else np.nan
        )
        downside_20 = returns.tail(20).clip(upper=0)
        downside_volatility_20 = (
            float(downside_20.std(ddof=0) * math.sqrt(252))
            if enough(downside_20, 20)
            else np.nan
        )
        downside = returns.tail(60).clip(upper=0)
        downside_volatility = (
            float(downside.std(ddof=0) * math.sqrt(252))
            if enough(downside, 60)
            else np.nan
        )
        drawdown = _max_drawdown(returns.tail(120)) if enough(returns, 120) else np.nan
        liquidity = (
            float(np.log1p(max(0.0, amount.tail(20).mean())))
            if enough(amount, 20)
            else np.nan
        )
        amihud_values = returns.abs() / (amount.abs() + 1e-12)
        amihud = (
            float(amihud_values.tail(20).mean())
            if enough(amihud_values, 20)
            else np.nan
        )
        turnover_stability = (
            -float(turnover_series.tail(60).std(ddof=0))
            if enough(turnover_series, 60)
            else np.nan
        )

        benchmark_series = benchmark["series_by_code"][code]
        aligned = pd.concat(
            [
                group.set_index("date")["daily_total_return"].astype(float).rename("stock"),
                benchmark_series.astype(float).rename("benchmark"),
            ],
            axis=1,
            join="inner",
        ).dropna()
        regression = aligned.tail(120)
        if len(regression) >= 96 and regression["benchmark"].var(ddof=0) > 0:
            beta = float(
                regression[["stock", "benchmark"]].cov(ddof=0).iloc[0, 1]
                / regression["benchmark"].var(ddof=0)
            )
            correlation = float(regression["stock"].corr(regression["benchmark"]))
            residuals = regression["stock"] - beta * regression["benchmark"]
            idio = float(residuals.std(ddof=0) * math.sqrt(252))
            residual_momentum = float(residuals.iloc[:-5].sum()) if len(residuals) > 5 else np.nan
        else:
            beta = correlation = idio = residual_momentum = np.nan
        short_regression = aligned.tail(60)
        if (
            len(short_regression) >= 48
            and short_regression["benchmark"].var(ddof=0) > 0
        ):
            short_beta = float(
                short_regression[["stock", "benchmark"]]
                .cov(ddof=0)
                .iloc[0, 1]
                / short_regression["benchmark"].var(ddof=0)
            )
            residual_momentum_20 = float(
                (
                    short_regression["stock"]
                    - short_beta * short_regression["benchmark"]
                )
                .tail(20)
                .sum()
            )
        else:
            residual_momentum_20 = np.nan

        benchmark_close = (
            (1.0 + benchmark_series.fillna(0.0)).cumprod()
            if benchmark["fallback_used"]
            else benchmark["close"]
        )
        benchmark_mom_60_skip5 = _momentum(benchmark_close, 60, 5)
        benchmark_mom_120_skip5 = _momentum(benchmark_close, 120, 5)
        benchmark_mom_20 = _momentum(benchmark_close, 20)
        excess_20 = (
            momentum_20 - benchmark_mom_20
            if np.isfinite(momentum_20) and np.isfinite(benchmark_mom_20)
            else np.nan
        )
        excess_60 = (
            momentum_60_skip5 - benchmark_mom_60_skip5
            if np.isfinite(momentum_60_skip5) and np.isfinite(benchmark_mom_60_skip5)
            else np.nan
        )
        excess_120 = (
            momentum_120_skip5 - benchmark_mom_120_skip5
            if np.isfinite(momentum_120_skip5) and np.isfinite(benchmark_mom_120_skip5)
            else np.nan
        )

        members = [member for member in sector_members[sector_by_code[code]] if member != code]
        sector_benchmark = return_pivot.reindex(columns=members).mean(axis=1, skipna=True)
        sector_window = sector_benchmark.loc[: formation_date].tail(60)
        sector_momentum = (
            float((1.0 + sector_window.iloc[:-5].dropna()).prod() - 1.0)
            if len(sector_window.dropna()) >= 48 and len(sector_window) > 5
            else np.nan
        )
        sector_excess = (
            momentum_60_skip5 - sector_momentum
            if np.isfinite(momentum_60_skip5) and np.isfinite(sector_momentum)
            else np.nan
        )
        sector_window_20 = sector_benchmark.loc[: formation_date].tail(20)
        sector_momentum_20 = (
            float((1.0 + sector_window_20.dropna()).prod() - 1.0)
            if len(sector_window_20.dropna()) >= 16
            else np.nan
        )
        sector_excess_20 = (
            momentum_20 - sector_momentum_20
            if np.isfinite(momentum_20) and np.isfinite(sector_momentum_20)
            else np.nan
        )

        recent_60 = group.tail(60).copy()
        if {"close_price", "limit_down_price"} <= set(recent_60):
            is_limit_down = (
                recent_60["limit_down_price"].notna()
                & (recent_60["close_price"] <= recent_60["limit_down_price"] * 1.0001)
            )
        else:
            is_limit_down = pd.Series(False, index=recent_60.index)
        if "close_change_ratio" in recent_60:
            is_limit_down |= recent_60["close_change_ratio"] <= -0.095
        ages = np.arange(len(recent_60) - 1, -1, -1)
        limit_down_risk = float(
            np.sum(is_limit_down.to_numpy(dtype=float) * np.exp(-ages / 20.0))
        )

        rows.append(
            {
                "code": code,
                "momentum_5": momentum_5,
                "momentum_10": momentum_10,
                "momentum_20": momentum_20,
                "momentum_acceleration_5_20": momentum_acceleration,
                "excess_momentum_20": excess_20,
                "momentum_60_skip5": momentum_60_skip5,
                "momentum_120_skip5": momentum_120_skip5,
                "excess_momentum_60_skip5": excess_60,
                "excess_momentum_120_skip5": excess_120,
                "residual_momentum_120": residual_momentum,
                "residual_momentum_20": residual_momentum_20,
                "reversal_5": reversal_5,
                "trend_20_60": trend,
                "price_position_120": price_position,
                "price_breakout_20": price_breakout_20,
                "amount_ratio_5_20": amount_ratio_5_20,
                "amount_ratio_20_60": amount_ratio,
                "price_volume_corr_20": price_volume_corr_20,
                "turnover_20": turnover_20,
                "turnover_change_5_20": turnover_change_5_20,
                "volatility_20": volatility_20,
                "volatility_60": volatility,
                "downside_volatility_20": downside_volatility_20,
                "downside_volatility_60": downside_volatility,
                "max_drawdown_120": drawdown,
                "beta_benchmark_120": beta,
                "benchmark_corr_120": correlation,
                "idio_volatility_120": idio,
                "sector_excess_mom_60": sector_excess,
                "sector_excess_mom_20": sector_excess_20,
                "amihud_20": amihud,
                "liquidity_20": liquidity,
                "turnover_stability_60": turnover_stability,
                "limit_down_risk_60": limit_down_risk,
                "benchmark_code": benchmark["benchmark_code"],
                "benchmark_return": benchmark["benchmark_return"],
                "benchmark_fallback_used": int(benchmark["fallback_used"]),
                "benchmark_momentum_20": benchmark["benchmark_momentum_20"],
                "benchmark_momentum_60": benchmark["benchmark_momentum_60"],
                "benchmark_volatility_20": benchmark["benchmark_volatility_20"],
                "market_regime": benchmark["market_regime"],
            }
        )
    result = pd.DataFrame(rows)
    result["_sector"] = result["code"].map(sector_by_code)
    sector_amount_median = result.groupby("_sector")[
        "amount_ratio_5_20"
    ].transform("median")
    result["sector_excess_amount_ratio_5_20"] = (
        result["amount_ratio_5_20"] - sector_amount_median
    )
    return result.drop(columns="_sector")


def _merge_latest_values(
    result: pd.DataFrame,
    frame: pd.DataFrame,
    formation_date: pd.Timestamp,
    max_age_days: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    latest = _latest_pit(frame, formation_date, max_age_days=max_age_days)
    if latest.empty:
        return result, latest
    metadata = {
        "period_end",
        "source_available_date",
        "available_date",
        "effective_date_fallback_flag",
        "data_age_days",
        "statement_type",
        "financial_source",
    }
    value_columns = [
        column
        for column in latest.columns
        if column not in metadata | {"code"} and column not in result.columns
    ]
    if value_columns:
        result = result.merge(
            latest[["code", *value_columns]], on="code", how="left", validate="one_to_one"
        )
    return result, latest


def compute_fundamentals(
    effective_sources: Mapping[str, pd.DataFrame],
    base: pd.DataFrame,
    formation_date: pd.Timestamp,
    config: FactorConfig,
) -> tuple[pd.DataFrame, dict]:
    """Build announcement-date-aware financial, valuation and dividend factors."""
    result = base[["code"]].copy()
    latest_frames: dict[str, pd.DataFrame] = {}
    freshness_rows: list[pd.DataFrame] = []
    for filename in sorted(FINANCIAL_FILES):
        max_age = (
            config.annual_max_age_days
            if filename == "FI_T11.csv"
            else config.financial_max_age_days
        )
        result, latest = _merge_latest_values(
            result,
            effective_sources.get(filename, pd.DataFrame()),
            formation_date,
            max_age,
        )
        latest_frames[filename] = latest
        if not latest.empty:
            freshness_rows.append(latest[["code", "available_date"]])
            age_by_code = (
                formation_date
                - latest.set_index("code")["available_date"]
            ).dt.days
            result[f"freshness_days__{Path(filename).stem}"] = (
                result["code"].map(age_by_code)
            )

    market = base[["code", "close_price", "total_market_value"]].copy()
    market["market_cap_cny"] = (
        market["total_market_value"] * config.market_cap_unit_multiplier
    )
    result = result.merge(
        market[["code", "close_price", "market_cap_cny"]],
        on="code",
        how="left",
        validate="one_to_one",
    )
    for column in (
        "eps_ttm_report_capital",
        "paid_in_capital",
        "total_revenue_per_share_ttm",
        "parent_equity",
        "total_assets",
    ):
        if column not in result:
            result[column] = np.nan
    result["net_profit_ttm"] = (
        result["eps_ttm_report_capital"] * result["paid_in_capital"]
    )
    result["revenue_ttm"] = (
        result["total_revenue_per_share_ttm"] * result["paid_in_capital"]
    )
    result["earnings_yield_ttm"] = result["net_profit_ttm"] / result["market_cap_cny"]
    result["book_to_price"] = result["parent_equity"] / result["market_cap_cny"]
    result["sales_to_price_ttm"] = result["revenue_ttm"] / result["market_cap_cny"]
    result["equity_ratio"] = result["parent_equity"] / result["total_assets"]
    if "asset_liability_ratio" not in result:
        result["asset_liability_ratio"] = np.nan
    result["leverage_quality"] = -result["asset_liability_ratio"]
    result["net_profit_growth_yoy"] = result.get(
        "net_profit_growth_yoy_abs_base", pd.Series(np.nan, index=result.index)
    ).fillna(
        result.get(
            "net_profit_growth_yoy_positive_base", pd.Series(np.nan, index=result.index)
        )
    )
    result["revenue_growth_yoy"] = result.get(
        "revenue_growth_yoy_abs_base", pd.Series(np.nan, index=result.index)
    ).fillna(
        result.get(
            "revenue_growth_yoy_positive_base", pd.Series(np.nan, index=result.index)
        )
    )
    result["asset_growth_yoy"] = result.get(
        "asset_growth_yoy_abs_base", pd.Series(np.nan, index=result.index)
    )
    for column in (
        "net_profit_growth_yoy",
        "revenue_growth_yoy",
        "asset_growth_yoy",
        "eps_growth_qoq",
    ):
        if column in result:
            result[column] = result[column].clip(-5.0, 5.0)

    roe_history = effective_sources.get("FI_T5.csv", pd.DataFrame())
    roe_stability: dict[str, float] = {}
    if not roe_history.empty:
        eligible = roe_history[
            roe_history["available_date"].notna()
            & (roe_history["available_date"] <= formation_date)
        ].sort_values(["code", "period_end", "available_date"])
        eligible = eligible.drop_duplicates(["code", "period_end"], keep="last")
        roe_stability = (
            eligible.groupby("code")["roe_average_equity"]
            .apply(lambda values: -float(values.tail(8).std(ddof=0)) if values.tail(8).notna().sum() >= 4 else np.nan)
            .to_dict()
        )
    result["roe_stability_8q"] = result["code"].map(roe_stability)

    income_history = effective_sources.get("FS_Comins.csv", pd.DataFrame())
    earnings_stability: dict[str, float] = {}
    if not income_history.empty:
        eligible = income_history[
            income_history["available_date"].notna()
            & (income_history["available_date"] <= formation_date)
        ].sort_values(["code", "period_end", "available_date"])
        eligible = eligible.drop_duplicates(["code", "period_end"], keep="last")
        for code, group in eligible.groupby("code"):
            profit = group.sort_values("period_end")["parent_net_profit"]
            growth = profit.pct_change(4).replace([np.inf, -np.inf], np.nan).tail(8)
            earnings_stability[code] = (
                -float(growth.std(ddof=0)) if growth.notna().sum() >= 4 else np.nan
            )
    result["earnings_stability_8q"] = result["code"].map(earnings_stability)

    capital = effective_sources.get("TRD_Cptl.csv", pd.DataFrame())
    capital_rows: dict[str, dict] = {}
    capital_eligible_rows = 0
    if not capital.empty:
        eligible_capital = capital[
            capital["available_date"].notna()
            & (capital["available_date"] <= formation_date)
        ].copy()
        eligible_capital = eligible_capital.sort_values(
            ["code", "distribution_type", "distribution_ex_date", "available_date"]
        ).drop_duplicates(
            ["code", "distribution_type", "distribution_ex_date", "source_available_date"],
            keep="last",
        )
        capital_eligible_rows = int(len(eligible_capital))
        current_start = formation_date - pd.Timedelta(days=365)
        previous_start = formation_date - pd.Timedelta(days=730)
        for code, group in eligible_capital.groupby("code"):
            cash = group[group["distribution_type"].astype("string").str.upper().eq("CA")]
            stock = group[group["distribution_type"].astype("string").str.upper().eq("SD")]
            current_cash = cash[cash["available_date"] > current_start]
            previous_cash = cash[
                (cash["available_date"] > previous_start)
                & (cash["available_date"] <= current_start)
            ]
            current_per_share = float(
                current_cash["distribution_amount_per_share"].fillna(0).sum()
            )
            previous_per_share = float(
                previous_cash["distribution_amount_per_share"].fillna(0).sum()
            )
            growth = (
                current_per_share / previous_per_share - 1.0
                if previous_per_share > 0
                else np.nan
            )
            current_stock = stock[stock["available_date"] > current_start]
            capital_rows[code] = {
                "capital_cash_history_available": bool(len(cash)),
                "capital_distribution_per_share_365d": current_per_share,
                "capital_distribution_previous_365d": previous_per_share,
                "capital_distribution_growth": growth,
                "capital_distribution_event_count_365d": int(len(current_cash)),
                "stock_distribution_ratio_365d": float(
                    current_stock["distribution_amount_per_share"].fillna(0).sum()
                ),
                "stock_distribution_event_count_365d": int(len(current_stock)),
                "capital_distribution_latest_available_date": (
                    cash["available_date"].max() if len(cash) else pd.NaT
                ),
            }
    capital_frame = (
        pd.DataFrame.from_dict(capital_rows, orient="index")
        .rename_axis("code")
        .reset_index()
        if capital_rows
        else pd.DataFrame({"code": result["code"]})
    )
    result = result.merge(capital_frame, on="code", how="left", validate="one_to_one")

    dividends = effective_sources.get("CD_Dividend.csv", pd.DataFrame())
    fallback_rows: dict[str, dict] = {}
    if not dividends.empty:
        eligible = dividends[
            dividends["available_date"].notna()
            & (dividends["available_date"] <= formation_date)
        ].sort_values(["code", "dividend_financial_year", "available_date"])
        eligible = eligible.drop_duplicates(
            ["code", "dividend_financial_year"], keep="last"
        )
        for code, group in eligible.groupby("code"):
            group = group.sort_values("dividend_financial_year")
            last_365 = group[
                group["available_date"] > formation_date - pd.Timedelta(days=365)
            ]
            per_share = float(last_365["dividend_per_share_pre_tax"].fillna(0).sum())
            annual = (
                group.groupby("dividend_financial_year")["dividend_per_share_pre_tax"]
                .sum(min_count=1)
                .dropna()
            )
            growth = (
                float(annual.iloc[-1] / annual.iloc[-2] - 1.0)
                if len(annual) >= 2 and annual.iloc[-2] != 0
                else np.nan
            )
            fallback_rows[code] = {
                "fallback_dividend_per_share_365d": per_share,
                "fallback_dividend_growth": growth,
            }
    fallback_frame = (
        pd.DataFrame.from_dict(fallback_rows, orient="index")
        .rename_axis("code")
        .reset_index()
        if fallback_rows
        else pd.DataFrame({"code": result["code"]})
    )
    result = result.merge(fallback_frame, on="code", how="left", validate="one_to_one")
    has_capital_cash = result.get(
        "capital_cash_history_available",
        pd.Series(False, index=result.index),
    ).astype("boolean").fillna(False).astype(bool)
    result["dividend_per_share_365d"] = result.get(
        "capital_distribution_per_share_365d",
        pd.Series(np.nan, index=result.index),
    ).where(
        has_capital_cash,
        result.get(
            "fallback_dividend_per_share_365d",
            pd.Series(np.nan, index=result.index),
        ),
    )
    result["dividend_growth_calculated"] = result.get(
        "capital_distribution_growth",
        pd.Series(np.nan, index=result.index),
    ).where(
        has_capital_cash,
        result.get("fallback_dividend_growth", pd.Series(np.nan, index=result.index)),
    )
    result["dividend_data_source"] = np.select(
        [
            has_capital_cash,
            result.get(
                "fallback_dividend_per_share_365d",
                pd.Series(np.nan, index=result.index),
            ).notna(),
        ],
        ["TRD_Cptl.csv", "CD_Dividend.csv_fallback"],
        default="unavailable",
    )
    if "dividend_per_share_365d" not in result:
        result["dividend_per_share_365d"] = 0.0
    result["dividend_per_share_365d"] = result["dividend_per_share_365d"].fillna(0.0)
    result["capital_distribution_yield_365d"] = (
        result.get(
            "capital_distribution_per_share_365d",
            pd.Series(np.nan, index=result.index),
        )
        / result["close_price"]
    )
    result["dividend_yield_ttm"] = (
        result["dividend_per_share_365d"] / result["close_price"]
    )
    calculated_payout = (
        result["dividend_per_share_365d"] / result["eps_ttm_report_capital"]
    )
    result["payout_ratio"] = calculated_payout.replace([np.inf, -np.inf], np.nan)
    if "dividend_payout_ratio" in result:
        result["payout_ratio"] = result["payout_ratio"].fillna(
            result["dividend_payout_ratio"]
        )
    result["dividend_growth"] = result.get(
        "dividend_growth_calculated", pd.Series(np.nan, index=result.index)
    )
    if "dividend_per_share_growth" in result:
        result["dividend_growth"] = result["dividend_growth"].fillna(
            result["dividend_per_share_growth"]
        )

    unit_ratio_median = np.nan
    if "enterprise_market_value_report_date" in result:
        ratio = (
            result["market_cap_cny"] / result["enterprise_market_value_report_date"]
        ).replace([np.inf, -np.inf], np.nan)
        unit_ratio_median = float(ratio.median())
        if not (
            config.market_cap_ratio_low
            <= unit_ratio_median
            <= config.market_cap_ratio_high
        ):
            raise ValueError(
                "market-cap unit validation failed: median current/report-date ratio "
                f"{unit_ratio_median:.4f} is outside "
                f"[{config.market_cap_ratio_low}, {config.market_cap_ratio_high}]"
            )

    if freshness_rows:
        financial_freshness_columns = [
            column
            for column in result
            if column.startswith("freshness_days__")
        ]
        # Conservative source age.  The Alpha-level calculation below then
        # combines this only for financial factors and by their actual weights.
        result["financial_freshness_days"] = result[
            financial_freshness_columns
        ].max(axis=1, skipna=True)
    else:
        result["financial_freshness_days"] = np.nan
    return result, {
        "market_cap_unit_multiplier": config.market_cap_unit_multiplier,
        "market_cap_unit_ratio_median": unit_ratio_median,
        "financial_snapshot_rows": {
            filename: int(len(frame)) for filename, frame in latest_frames.items()
        },
        "capital_distribution": {
            "source": "TRD_Cptl.csv",
            "eligible_rows": capital_eligible_rows,
            "cash_distribution_type": "CA",
            "stock_distribution_type": "SD",
            "cash_primary_stock_count": int(has_capital_cash.sum()),
            "fallback_stock_count": int(
                result["dividend_data_source"].eq("CD_Dividend.csv_fallback").sum()
            ),
            "future_rows_used": 0,
        },
        "financial_future_rows_used": 0,
    }


def _deduplicate_reports(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    keys = [
        column
        for column in ("code", "report_id", "forecast_end_date")
        if column in frame
    ]
    if "report_id" in frame and frame["report_id"].notna().any():
        return frame.sort_values("available_date").drop_duplicates(keys, keep="last")
    fallback = [
        column
        for column in ("code", "institution_id", "forecast_end_date", "report_date")
        if column in frame
    ]
    return frame.sort_values("available_date").drop_duplicates(fallback, keep="last")


def _consensus_as_of(
    forecast: pd.DataFrame,
    code: str,
    target_date: pd.Timestamp,
    as_of: pd.Timestamp,
    config: FactorConfig,
) -> dict:
    if forecast.empty or pd.isna(target_date):
        return {}
    window_start = as_of - pd.Timedelta(days=config.analyst_consensus_days)
    selected = forecast[
        (forecast["code"] == code)
        & (forecast["forecast_end_date"] == target_date)
        & forecast["available_date"].notna()
        & (forecast["available_date"] <= as_of)
        & (forecast["available_date"] >= window_start)
    ].copy()
    selected = _deduplicate_reports(selected)
    if "institution_id" in selected:
        selected = selected.sort_values("available_date").drop_duplicates(
            ["code", "institution_id", "forecast_end_date"], keep="last"
        )
    reports = len(selected)
    institutions = (
        int(selected["institution_id"].nunique(dropna=True))
        if "institution_id" in selected
        else reports
    )
    if reports < config.analyst_min_reports or institutions < config.analyst_min_institutions:
        return {
            "reports": reports,
            "institutions": institutions,
            "latest_available_date": selected["available_date"].max()
            if reports
            else pd.NaT,
        }
    result: dict[str, float | int | pd.Timestamp] = {
        "reports": reports,
        "institutions": institutions,
        "latest_available_date": selected["available_date"].max(),
    }
    for column in (
        "forecast_eps",
        "forecast_parent_net_profit",
        "forecast_revenue",
        "forecast_roe",
    ):
        if column in selected:
            result[column] = float(selected[column].median())
    eps = pd.to_numeric(selected.get("forecast_eps"), errors="coerce").dropna()
    if len(eps) >= config.analyst_min_reports:
        median = float(eps.median())
        mad = float((eps - median).abs().median())
        result["forecast_dispersion_180d"] = -mad / (abs(median) + 1e-12)
    return result


def _decayed_consensus_as_of(
    forecast: pd.DataFrame,
    code: str,
    target_date: pd.Timestamp,
    as_of: pd.Timestamp,
    half_life_days: int,
    config: FactorConfig,
) -> dict:
    """Build a PIT consensus that gives newer reports exponentially more weight."""
    if forecast.empty or pd.isna(target_date):
        return {}
    selected = forecast[
        (forecast["code"] == code)
        & (forecast["forecast_end_date"] == target_date)
        & forecast["available_date"].notna()
        & (forecast["available_date"] <= as_of)
        & (
            forecast["available_date"]
            >= as_of - pd.Timedelta(days=config.analyst_consensus_days)
        )
    ].copy()
    selected = _deduplicate_reports(selected)
    if "institution_id" in selected:
        selected = selected.sort_values("available_date").drop_duplicates(
            ["code", "institution_id", "forecast_end_date"], keep="last"
        )
    institutions = (
        int(selected["institution_id"].nunique(dropna=True))
        if "institution_id" in selected
        else len(selected)
    )
    if (
        len(selected) < config.analyst_min_reports
        or institutions < config.analyst_min_institutions
    ):
        return {}
    ages = (as_of - selected["available_date"]).dt.days.clip(lower=0)
    weights = np.power(0.5, ages / float(half_life_days))
    result: dict[str, float] = {}
    for column in ("forecast_eps", "forecast_parent_net_profit"):
        values = pd.to_numeric(selected.get(column), errors="coerce")
        valid = values.notna() & pd.Series(weights, index=selected.index).gt(0)
        if int(valid.sum()) >= config.analyst_min_reports:
            result[column] = float(
                np.average(values[valid], weights=np.asarray(weights)[valid.to_numpy()])
            )
    return result


def _rating_value(value: object) -> float:
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return np.nan
    if any(term in text for term in ("强烈推荐", "买入", "推荐")):
        return 1.0
    if any(term in text for term in ("增持", "优于大市", "谨慎推荐")):
        return 0.5
    if any(term in text for term in ("中性", "持有", "同步大市")):
        return 0.0
    if any(term in text for term in ("减持", "弱于大市")):
        return -0.5
    if any(term in text for term in ("卖出", "回避")):
        return -1.0
    try:
        numeric = float(text)
    except ValueError:
        return np.nan
    return float(np.clip(numeric, -1.0, 1.0))


def _rating_change_value(value: object) -> float:
    text = str(value).strip()
    if "上调" in text:
        return 1.0
    if "下调" in text:
        return -1.0
    if any(term in text for term in ("维持", "首次", "无")):
        return 0.0
    return np.nan


def compute_analyst_factors(
    effective_sources: Mapping[str, pd.DataFrame],
    base: pd.DataFrame,
    formation_date: pd.Timestamp,
    config: FactorConfig,
) -> tuple[pd.DataFrame, dict]:
    """Compute deduplicated consensus, revisions, ratings and target-price factors."""
    forecast = effective_sources.get("AF_Forecast.csv", pd.DataFrame())
    if not forecast.empty:
        forecast = forecast[
            forecast["available_date"].notna()
            & (forecast["available_date"] <= formation_date)
            & forecast["forecast_end_date"].notna()
        ].copy()
        forecast = _deduplicate_reports(forecast)
    target_by_code: dict[str, pd.Timestamp] = {}
    if not forecast.empty:
        future = forecast[forecast["forecast_end_date"] >= formation_date]
        target_by_code = future.groupby("code")["forecast_end_date"].min().to_dict()

    ratings = effective_sources.get("AF_Bench.csv", pd.DataFrame())
    targets = effective_sources.get("AF_TARGETVALUE.csv", pd.DataFrame())
    rows: list[dict] = []
    for row in base[["code", "close_price"]].itertuples(index=False):
        code = row.code
        target_date = target_by_code.get(code, pd.NaT)
        current = _consensus_as_of(
            forecast, code, target_date, formation_date, config
        )
        old_30 = _consensus_as_of(
            forecast,
            code,
            target_date,
            formation_date - pd.Timedelta(days=30),
            config,
        )
        old_90 = _consensus_as_of(
            forecast,
            code,
            target_date,
            formation_date - pd.Timedelta(days=90),
            config,
        )
        old_20 = _consensus_as_of(
            forecast,
            code,
            target_date,
            formation_date - pd.Timedelta(days=20),
            config,
        )
        old_40 = _consensus_as_of(
            forecast,
            code,
            target_date,
            formation_date - pd.Timedelta(days=40),
            config,
        )
        output = {
            "code": code,
            "analyst_target_period": target_date,
            "analyst_report_count_180d": current.get("reports", 0),
            "analyst_institution_count_180d": current.get("institutions", 0),
            "analyst_consensus_eps": current.get("forecast_eps", np.nan),
            "analyst_consensus_parent_profit": current.get(
                "forecast_parent_net_profit", np.nan
            ),
            "analyst_consensus_revenue": current.get("forecast_revenue", np.nan),
            "forecast_dispersion_180d": current.get(
                "forecast_dispersion_180d", np.nan
            ),
            "analyst_latest_available_date": current.get(
                "latest_available_date", pd.NaT
            ),
        }
        output["analyst_coverage_180d"] = math.log1p(
            int(current.get("institutions", 0))
        )
        for days, old in ((20, old_20), (30, old_30), (40, old_40), (90, old_90)):
            output[f"eps_revision_{days}d"] = _sym_change(
                float(current.get("forecast_eps", np.nan)),
                float(old.get("forecast_eps", np.nan)),
            )
            output[f"profit_revision_{days}d"] = _sym_change(
                float(current.get("forecast_parent_net_profit", np.nan)),
                float(old.get("forecast_parent_net_profit", np.nan)),
            )
        for half_life in (20, 40):
            decayed_current = _decayed_consensus_as_of(
                forecast,
                code,
                target_date,
                formation_date,
                half_life,
                config,
            )
            decayed_old = _decayed_consensus_as_of(
                forecast,
                code,
                target_date,
                formation_date - pd.Timedelta(days=half_life),
                half_life,
                config,
            )
            output[f"eps_revision_decay_{half_life}d"] = _sym_change(
                float(decayed_current.get("forecast_eps", np.nan)),
                float(decayed_old.get("forecast_eps", np.nan)),
            )
            output[f"profit_revision_decay_{half_life}d"] = _sym_change(
                float(
                    decayed_current.get(
                        "forecast_parent_net_profit", np.nan
                    )
                ),
                float(
                    decayed_old.get(
                        "forecast_parent_net_profit", np.nan
                    )
                ),
            )
        output["revenue_revision_90d"] = _sym_change(
            float(current.get("forecast_revenue", np.nan)),
            float(old_90.get("forecast_revenue", np.nan)),
        )
        consensus_eps = output["analyst_consensus_eps"]
        output["forward_earnings_yield"] = (
            float(consensus_eps / row.close_price)
            if np.isfinite(consensus_eps) and row.close_price
            else np.nan
        )

        if forecast.empty:
            for days in (20, 40, 90):
                output[f"report_attention_change_{days}d"] = np.nan
            for half_life in (20, 40):
                output[f"report_attention_decay_{half_life}d"] = np.nan
        else:
            code_reports = forecast[forecast["code"] == code]
            for days in (20, 40, 90):
                current_reports = code_reports[
                    (
                        code_reports["available_date"]
                        > formation_date - pd.Timedelta(days=days)
                    )
                    & (code_reports["available_date"] <= formation_date)
                ]
                previous_reports = code_reports[
                    (
                        code_reports["available_date"]
                        > formation_date - pd.Timedelta(days=2 * days)
                    )
                    & (
                        code_reports["available_date"]
                        <= formation_date - pd.Timedelta(days=days)
                    )
                ]
                current_count = current_reports["report_id"].nunique(dropna=True)
                previous_count = previous_reports["report_id"].nunique(dropna=True)
                output[f"report_attention_change_{days}d"] = float(
                    (current_count - previous_count) / max(1, previous_count)
                )
            unique_reports = code_reports.sort_values(
                "available_date"
            ).drop_duplicates("report_id", keep="last")
            report_ages = (
                formation_date - unique_reports["available_date"]
            ).dt.days.clip(lower=0)
            for half_life in (20, 40):
                output[f"report_attention_decay_{half_life}d"] = float(
                    np.power(0.5, report_ages / float(half_life)).sum()
                )

        selected_ratings = pd.DataFrame()
        if not ratings.empty:
            selected_ratings = ratings[
                (ratings["code"] == code)
                & ratings["available_date"].notna()
                & (ratings["available_date"] <= formation_date)
                & (ratings["available_date"] >= formation_date - pd.Timedelta(days=180))
            ].copy()
            if pd.notna(target_date) and "forecast_end_date" in selected_ratings:
                selected_ratings = selected_ratings[
                    selected_ratings["forecast_end_date"] == target_date
                ]
            selected_ratings = _deduplicate_reports(selected_ratings)
            if "institution_id" in selected_ratings:
                selected_ratings = selected_ratings.sort_values(
                    "available_date"
                ).drop_duplicates(["code", "institution_id"], keep="last")
        output["rating_score_180d"] = (
            float(selected_ratings["standard_rating"].map(_rating_value).mean())
            if not selected_ratings.empty
            else np.nan
        )
        recent_changes = selected_ratings[
            selected_ratings["available_date"]
            >= formation_date - pd.Timedelta(days=90)
        ] if not selected_ratings.empty else selected_ratings
        output["rating_change_90d"] = (
            float(recent_changes["rating_change"].map(_rating_change_value).mean())
            if not recent_changes.empty
            else np.nan
        )

        selected_targets = pd.DataFrame()
        if not targets.empty:
            selected_targets = targets[
                (targets["code"] == code)
                & targets["available_date"].notna()
                & (targets["available_date"] <= formation_date)
                & (targets["available_date"] >= formation_date - pd.Timedelta(days=180))
            ].copy()
            selected_targets = selected_targets.sort_values(
                "available_date"
            ).drop_duplicates(["code", "report_id"], keep="last")
        target_midpoints = (
            selected_targets[["target_price_min", "target_price_max"]]
            .mean(axis=1, skipna=True)
            if not selected_targets.empty
            else pd.Series(dtype=float)
        )
        for days in (180,):
            if selected_targets.empty:
                window_targets = selected_targets
            else:
                window_targets = selected_targets[
                    selected_targets["available_date"]
                    >= formation_date - pd.Timedelta(days=days)
                ]
            midpoint = (
                window_targets[["target_price_min", "target_price_max"]]
                .mean(axis=1, skipna=True)
                .median()
                if not window_targets.empty
                else np.nan
            )
            output[f"target_price_upside_{days}d"] = (
                float(midpoint / row.close_price - 1.0)
                if np.isfinite(midpoint) and row.close_price
                else np.nan
            )
        if not selected_targets.empty:
            target_ages = (
                formation_date - selected_targets["available_date"]
            ).dt.days.clip(lower=0)
            valid_midpoint = target_midpoints.notna()
            for half_life in (20, 40):
                weights = np.power(
                    0.5, target_ages / float(half_life)
                )
                decayed_midpoint = (
                    float(
                        np.average(
                            target_midpoints[valid_midpoint],
                            weights=np.asarray(weights)[
                                valid_midpoint.to_numpy()
                            ],
                        )
                    )
                    if valid_midpoint.any()
                    else np.nan
                )
                output[f"target_price_upside_decay_{half_life}d"] = (
                    float(decayed_midpoint / row.close_price - 1.0)
                    if np.isfinite(decayed_midpoint) and row.close_price
                    else np.nan
                )
        else:
            for half_life in (20, 40):
                output[f"target_price_upside_decay_{half_life}d"] = np.nan
        rows.append(output)

    result = pd.DataFrame(rows)
    latest_dates = pd.to_datetime(result["analyst_latest_available_date"], errors="coerce")
    result["analyst_freshness_days"] = (formation_date - latest_dates).dt.days
    return result, {
        "forecast_rows_available_by_formation": int(len(forecast)),
        "target_period_coverage": int(result["analyst_target_period"].notna().sum()),
        "consensus_coverage": int(result["analyst_consensus_eps"].notna().sum()),
        "excluded_future_forecast_rows": int(
            (
                effective_sources.get("AF_Forecast.csv", pd.DataFrame()).get(
                    "available_date", pd.Series(dtype="datetime64[ns]")
                )
                > formation_date
            ).sum()
        ),
    }


PERFORMANCE_EVENT_SCORES = {
    "大增": 1.0,
    "预增": 1.0,
    "略增": 0.5,
    "扭亏": 0.8,
    "续盈": 0.2,
    "不确定": 0.0,
    "略降": -0.5,
    "预减": -0.5,
    "大降": -1.0,
    "续亏": -0.8,
    "转亏": -1.0,
    "首亏": -1.0,
}


def _performance_type_score(value: object) -> float:
    text = str(value).strip()
    for key, score in PERFORMANCE_EVENT_SCORES.items():
        if key in text:
            return score
    return 0.0


def compute_event_factors(
    effective_sources: Mapping[str, pd.DataFrame],
    prices: pd.DataFrame,
    base: pd.DataFrame,
    formation_date: pd.Timestamp,
    config: FactorConfig,
) -> tuple[pd.DataFrame, dict, dict[str, dict[str, int]]]:
    """Compute event, order-flow, suspension and special-treatment signals."""
    performance = effective_sources.get("FIN_F_ForecFin.csv", pd.DataFrame())
    quick = effective_sources.get("FIN_F_QuiTraFin.csv", pd.DataFrame())
    flow = effective_sources.get("LT_Dailyinfo.csv", pd.DataFrame())
    suspensions = effective_sources.get("TSR_Stkstat.csv", pd.DataFrame())
    special = effective_sources.get("SPT_Trdchg.csv", pd.DataFrame())
    special_company = effective_sources.get("SPT_Company.csv", pd.DataFrame())
    trading_dates = {
        code: pd.DatetimeIndex(group[group["date"] <= formation_date]["date"].sort_values().tail(20))
        for code, group in prices.groupby("code")
    }
    observations: dict[str, dict[str, int]] = {}
    rows: list[dict] = []
    for code in base["code"]:
        output = {"code": code}
        observed: dict[str, int] = {}

        selected = pd.DataFrame()
        if not performance.empty:
            selected = performance[
                (performance["code"] == code)
                & performance["available_date"].notna()
                & (performance["available_date"] <= formation_date)
            ].copy()
            selected = selected.sort_values(
                ["period_end", "performance_forecast_revision_no", "available_date"]
            ).drop_duplicates(["code", "period_end"], keep="last")
        if selected.empty:
            output["performance_forecast_event"] = 0.0
            output["performance_event_freshness_days"] = np.nan
            observed["performance_forecast_event"] = 0
        else:
            event = selected.sort_values("available_date").iloc[-1]
            growth_values = pd.to_numeric(
                pd.Series(
                    [
                        event.get("forecast_parent_profit_growth_low", np.nan),
                        event.get("forecast_parent_profit_growth_high", np.nan),
                    ]
                ),
                errors="coerce",
            )
            midpoint = (
                float(growth_values.mean()) if growth_values.notna().any() else np.nan
            )
            growth_component = math.tanh(midpoint / 100.0) if np.isfinite(midpoint) else 0.0
            raw_score = 0.7 * _performance_type_score(
                event.get("performance_forecast_type")
            ) + 0.3 * growth_component
            age = max(0, (formation_date - event["available_date"]).days)
            output["performance_forecast_event"] = float(
                raw_score * math.exp(-age / config.event_decay_days)
            )
            output["performance_event_freshness_days"] = float(age)
            observed["performance_forecast_event"] = 1

        selected_quick = pd.DataFrame()
        if not quick.empty:
            selected_quick = quick[
                (quick["code"] == code)
                & quick["available_date"].notna()
                & (quick["available_date"] <= formation_date)
            ].sort_values(
                ["period_end", "quick_report_revision_no", "available_date"]
            )
        quick_score = 0.0
        if not selected_quick.empty:
            latest_period = selected_quick["period_end"].max()
            revisions = selected_quick[
                selected_quick["period_end"] == latest_period
            ].sort_values(["quick_report_revision_no", "available_date"])
            if len(revisions) >= 2:
                old, new = revisions.iloc[-2], revisions.iloc[-1]
                changes = [
                    _sym_change(new.get(column, np.nan), old.get(column, np.nan))
                    for column in ("quick_report_eps", "quick_report_revenue")
                ]
                finite = [value for value in changes if np.isfinite(value)]
                if finite:
                    age = max(0, (formation_date - new["available_date"]).days)
                    quick_score = float(
                        np.mean(finite) * math.exp(-age / config.event_decay_days)
                    )
            observed["quick_report_revision"] = 1
            output["quick_report_freshness_days"] = float(
                max(
                    0,
                    (
                        formation_date
                        - selected_quick["available_date"].max()
                    ).days,
                )
            )
        else:
            observed["quick_report_revision"] = 0
            output["quick_report_freshness_days"] = np.nan
        output["quick_report_revision"] = quick_score

        dates = trading_dates[code]
        selected_flow = pd.DataFrame(index=dates)
        if not flow.empty:
            selected_flow = (
                flow[(flow["code"] == code) & (flow["date"] <= formation_date)]
                .sort_values("date")
                .drop_duplicates("date", keep="last")
                .set_index("date")
                .reindex(dates)
            )
        buy = pd.to_numeric(
            selected_flow.get(
                "aggressive_buy_amount", pd.Series(np.nan, index=dates)
            ),
            errors="coerce",
        )
        sell = pd.to_numeric(
            selected_flow.get(
                "aggressive_sell_amount", pd.Series(np.nan, index=dates)
            ),
            errors="coerce",
        )
        valid_order = buy.notna() & sell.notna()
        for window in (5, 10, 20):
            window_buy = buy.tail(window)
            window_sell = sell.tail(window)
            window_valid = window_buy.notna() & window_sell.notna()
            minimum = math.ceil(window * config.technical_min_window_ratio)
            if int(window_valid.sum()) >= minimum:
                denominator = (
                    window_buy[window_valid] + window_sell[window_valid]
                ).sum()
                output[f"order_imbalance_{window}"] = (
                    float(
                        (
                            window_buy[window_valid]
                            - window_sell[window_valid]
                        ).sum()
                        / denominator
                    )
                    if denominator
                    else 0.0
                )
                observed[f"order_imbalance_{window}"] = 1
            else:
                output[f"order_imbalance_{window}"] = np.nan
                observed[f"order_imbalance_{window}"] = 0
        daily_order_imbalance = (
            (buy - sell) / (buy + sell).replace(0, np.nan)
        ).dropna()
        output["order_imbalance_decay_5d"] = (
            float(
                daily_order_imbalance.ewm(
                    halflife=5.0, adjust=True
                ).mean().iloc[-1]
            )
            if len(daily_order_imbalance) >= 10
            else np.nan
        )
        observed["order_imbalance_decay_5d"] = int(
            np.isfinite(output["order_imbalance_decay_5d"])
        )
        large_buy = pd.to_numeric(
            selected_flow.get(
                "large_trade_buy_amount_ratio", pd.Series(np.nan, index=dates)
            ),
            errors="coerce",
        )
        large_sell = pd.to_numeric(
            selected_flow.get(
                "large_trade_sell_amount_ratio", pd.Series(np.nan, index=dates)
            ),
            errors="coerce",
        )
        large_net = large_buy - large_sell
        valid_large_net = large_net.tail(20).dropna()
        minimum_large = math.ceil(
            20 * config.technical_min_window_ratio
        )
        output["large_trade_net_buy_20"] = (
            float(valid_large_net.mean())
            if len(valid_large_net) >= minimum_large
            else np.nan
        )
        observed["large_trade_net_buy_20"] = int(
            np.isfinite(output["large_trade_net_buy_20"])
        )
        valid_flow_dates = selected_flow.index[
            selected_flow.notna().any(axis=1)
        ]
        output["order_flow_freshness_days"] = (
            float(max(0, (formation_date - valid_flow_dates.max()).days))
            if len(valid_flow_dates)
            else np.nan
        )

        selected_suspensions = pd.DataFrame()
        if not suspensions.empty:
            selected_suspensions = suspensions[
                (suspensions["code"] == code)
                & suspensions["available_date"].notna()
                & (suspensions["available_date"] <= formation_date)
                & (suspensions["available_date"] >= formation_date - pd.Timedelta(days=180))
            ].copy()
        suspension_risk = 0.0
        if not selected_suspensions.empty:
            ages = (formation_date - selected_suspensions["available_date"]).dt.days.clip(lower=0)
            durations = selected_suspensions["suspension_duration_hours"].fillna(4.0)
            suspension_risk = float(
                ((durations / 24.0) * np.exp(-ages / config.event_decay_days)).sum()
            )
        output["suspension_risk_180"] = suspension_risk
        output["suspension_event_freshness_days"] = (
            float(
                max(
                    0,
                    (
                        formation_date
                        - selected_suspensions["available_date"].max()
                    ).days,
                )
            )
            if not selected_suspensions.empty
            else np.nan
        )
        observed["suspension_risk_180"] = int(not selected_suspensions.empty)

        selected_special = pd.DataFrame()
        if not special.empty:
            selected_special = special[
                (special["code"] == code)
                & special["available_date"].notna()
                & (special["available_date"] <= formation_date)
                & (
                    special["special_treatment_execute_date"].isna()
                    | (special["special_treatment_execute_date"] <= formation_date)
                )
            ].sort_values("available_date")
        selected_special_company = pd.DataFrame()
        if not special_company.empty:
            selected_special_company = special_company[
                (special_company["code"] == code)
                & special_company["available_date"].notna()
                & (special_company["available_date"] <= formation_date)
            ].sort_values("available_date")
        special_observed = not selected_special.empty or not selected_special_company.empty
        output["special_treatment_risk"] = 1.0 if special_observed else 0.0
        special_dates = []
        if not selected_special.empty:
            special_dates.append(selected_special["available_date"].max())
        if not selected_special_company.empty:
            special_dates.append(
                selected_special_company["available_date"].max()
            )
        output["special_treatment_freshness_days"] = (
            float(max(0, (formation_date - max(special_dates)).days))
            if special_dates
            else np.nan
        )
        observed["special_treatment_risk"] = int(special_observed)
        observations[code] = observed
        rows.append(output)

    result = pd.DataFrame(rows)
    return result, {
        "performance_event_coverage": int(
            (result["performance_forecast_event"] != 0).sum()
        ),
        "quick_report_event_coverage": int((result["quick_report_revision"] != 0).sum()),
        "order_flow_valid_coverage": int(result["order_imbalance_20"].notna().sum()),
        "empty_special_treatment_source": bool(
            special.empty and special_company.empty
        ),
        "empty_special_treatment_maps_to_zero": bool(
            not (special.empty and special_company.empty)
            or result["special_treatment_risk"].eq(0).all()
        ),
    }, observations


def _expand_weights(weights: Mapping[str, float]) -> dict[str, float]:
    expanded: dict[str, float] = {}
    for factor, weight in weights.items():
        if factor in FACTOR_ALIASES:
            for child, child_weight in _expand_weights(FACTOR_ALIASES[factor]).items():
                expanded[child] = expanded.get(child, 0.0) + weight * child_weight
        else:
            expanded[factor] = expanded.get(factor, 0.0) + weight
    total = sum(expanded.values())
    return (
        {factor: weight / total for factor, weight in expanded.items()}
        if total > 0
        else {}
    )


def _all_scored_factors() -> set[str]:
    factors = {
        factor
        for groups in SECTOR_FACTOR_WEIGHTS.values()
        for weights in groups.values()
        for factor in _expand_weights(weights)
    }
    for weights in COMMON_FACTOR_WEIGHTS.values():
        factors.update(weights)
    factors.update(DIAGNOSTIC_FACTORS_20D)
    return factors


def _rank_to_unit(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    valid = numeric.notna()
    output = pd.Series(np.nan, index=values.index, dtype=float)
    count = int(valid.sum())
    if count == 1:
        output.loc[valid] = 0.0
    elif count > 1:
        ranks = numeric.loc[valid].rank(method="average")
        output.loc[valid] = 2.0 * (ranks - 1.0) / (count - 1.0) - 1.0
    return output


def _winsorize_by_sector(
    values: pd.Series, sectors: pd.Series, factor: str
) -> pd.Series:
    output = pd.Series(np.nan, index=values.index, dtype=float)
    converted = pd.to_numeric(values, errors="coerce")
    numeric = pd.Series(
        converted.to_numpy(dtype=float, na_value=np.nan), index=values.index
    ).replace([np.inf, -np.inf], np.nan)
    for sector, index in sectors.groupby(sectors).groups.items():
        current = numeric.loc[index]
        valid = current.dropna()
        if valid.empty:
            continue
        median = float(valid.median())
        mad = float((valid - median).abs().median())
        multiplier = (
            2.0
            if sector == SECTOR_CYCLICAL
            and factor
            in {
                "net_profit_growth_yoy",
                "revenue_growth_yoy",
                "asset_growth_yoy",
                "eps_growth_qoq",
            }
            else 3.0
        )
        if mad > 0 and np.isfinite(mad):
            low, high = median - multiplier * mad, median + multiplier * mad
        elif len(valid) >= 4:
            low, high = valid.quantile([0.025, 0.975])
        else:
            low, high = valid.min(), valid.max()
        output.loc[index] = current.clip(low, high)
    return output


def _factor_applicable(sector: str, factor: str) -> bool:
    if factor in DIAGNOSTIC_FACTORS_20D:
        return True
    custom = any(
        factor in _expand_weights(weights)
        for weights in SECTOR_FACTOR_WEIGHTS[sector].values()
    )
    common = any(factor in weights for weights in COMMON_FACTOR_WEIGHTS.values())
    return custom or common


def _factor_freshness_days(row: pd.Series, factor: str) -> float:
    """Age of the source family actually used by one scored factor."""
    formation_date = pd.Timestamp(row["formation_date"])
    price_date = row.get("latest_price_date", pd.NaT)
    price_age = (
        float(max(0, (formation_date - pd.Timestamp(price_date)).days))
        if pd.notna(price_date)
        else np.nan
    )
    analyst_markers = (
        "revision",
        "analyst_",
        "report_attention",
        "rating_",
        "target_price",
        "forecast_dispersion",
        "forward_earnings_yield",
    )
    price_markers = (
        "momentum",
        "volatility",
        "drawdown",
        "beta_",
        "benchmark_corr",
        "amihud",
        "liquidity",
        "turnover",
        "price_",
        "sector_excess",
        "residual_momentum",
        "limit_down",
        "market_cap",
    )
    if factor in {
        "order_imbalance_5",
        "order_imbalance_10",
        "order_imbalance_20",
        "order_imbalance_decay_5d",
        "large_trade_net_buy_20",
    }:
        value = row.get("order_flow_freshness_days", np.nan)
    elif factor == "performance_forecast_event":
        value = row.get("performance_event_freshness_days", np.nan)
    elif factor == "quick_report_revision":
        value = row.get("quick_report_freshness_days", np.nan)
    elif factor == "suspension_risk_180":
        value = row.get("suspension_event_freshness_days", np.nan)
    elif factor == "special_treatment_risk":
        value = row.get("special_treatment_freshness_days", np.nan)
    elif any(marker in factor for marker in analyst_markers):
        value = row.get("analyst_freshness_days", np.nan)
    elif any(marker in factor for marker in price_markers):
        value = price_age
    else:
        value = row.get("financial_freshness_days", np.nan)
    if pd.isna(value) or float(value) < 0:
        return 365.0
    return float(value)


def score_by_sector(
    raw: pd.DataFrame,
    event_observations: Mapping[str, Mapping[str, int]],
    config: FactorConfig,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Apply applicability, sector coverage, shrinkage and two-layer scoring."""
    scores = raw.copy()
    factors = sorted(_all_scored_factors())
    for factor in factors:
        if factor not in scores:
            scores[factor] = np.nan
    enabled: dict[tuple[str, str], bool] = {}
    disabled_reasons: dict[str, dict[str, str]] = {}
    coverage_rates: dict[str, dict[str, float]] = {}
    for sector, index in scores.groupby("sector").groups.items():
        disabled_reasons[sector] = {}
        coverage_rates[sector] = {}
        if len(index) < config.min_sector_size:
            raise ValueError(
                f"sector {sector} has {len(index)} stocks, below minimum {config.min_sector_size}"
            )
        for factor in factors:
            applicable = _factor_applicable(sector, factor)
            if not applicable:
                enabled[(sector, factor)] = False
                disabled_reasons[sector][factor] = "not_applicable"
                continue
            coverage = float(scores.loc[index, factor].notna().mean())
            coverage_rates[sector][factor] = coverage
            is_enabled = factor in EVENT_FACTORS or (
                coverage >= config.min_factor_sector_coverage
            )
            enabled[(sector, factor)] = is_enabled
            if not is_enabled:
                disabled_reasons[sector][factor] = (
                    f"coverage_{coverage:.1%}_below_"
                    f"{config.min_factor_sector_coverage:.1%}"
                )

    transformed: dict[str, pd.Series] = {}
    factor_score_columns: dict[str, pd.Series] = {}
    for factor in factors:
        directional = (
            _winsorize_by_sector(scores[factor], scores["sector"], factor)
            * FACTOR_DIRECTIONS.get(factor, 1)
        )
        transformed[factor] = directional
        factor_score = pd.Series(np.nan, index=scores.index, dtype=float)
        global_score = _rank_to_unit(directional)
        for sector, index in scores.groupby("sector").groups.items():
            if not enabled[(sector, factor)]:
                continue
            sector_score = _rank_to_unit(directional.loc[index])
            valid_count = int(directional.loc[index].notna().sum())
            shrink = valid_count / (valid_count + config.shrink_prior)
            factor_score.loc[index] = (
                shrink * sector_score + (1.0 - shrink) * global_score.loc[index]
            )
        factor_score_columns[f"score_{factor}"] = factor_score.clip(-1.0, 1.0)

        sector_median = directional.groupby(scores["sector"]).transform("median")
        neutral = directional - sector_median
        common_score = _rank_to_unit(neutral)
        for sector, index in scores.groupby("sector").groups.items():
            if not enabled[(sector, factor)]:
                common_score.loc[index] = np.nan
        factor_score_columns[f"_common_score_{factor}"] = common_score.clip(
            -1.0, 1.0
        )

    scores = pd.concat(
        [scores, pd.DataFrame(factor_score_columns, index=scores.index)], axis=1
    )

    effective_weights: dict[str, dict[str, dict[str, float]]] = {}
    group_coverage_columns: list[str] = []
    combined_weights_by_code: dict[str, dict[str, float]] = {}
    for sector, index in scores.groupby("sector").groups.items():
        effective_weights[sector] = {}
        sector_custom = pd.Series(0.0, index=index)
        for group, group_weight in GROUP_WEIGHTS[sector].items():
            configured = _expand_weights(SECTOR_FACTOR_WEIGHTS[sector][group])
            active = {
                factor: weight
                for factor, weight in configured.items()
                if enabled[(sector, factor)]
            }
            active_total = sum(active.values())
            active = (
                {factor: weight / active_total for factor, weight in active.items()}
                if active_total > 0
                else {}
            )
            effective_weights[sector][group] = active
            group_score = pd.Series(0.0, index=index)
            valid_weight = pd.Series(0.0, index=index)
            for factor, weight in active.items():
                values = scores.loc[index, f"score_{factor}"]
                group_score += values.fillna(0.0) * weight
                valid_weight += values.notna().astype(float) * weight
            low_coverage = valid_weight < config.min_group_coverage
            group_score.loc[low_coverage] = 0.0
            scores.loc[index, f"{group}_score"] = group_score
            coverage_column = f"{group}_coverage"
            scores.loc[index, coverage_column] = valid_weight
            group_coverage_columns.append(coverage_column)
            sector_custom += group_score * group_weight
            for row_index in index:
                code = scores.at[row_index, "code"]
                code_weights = combined_weights_by_code.setdefault(code, {})
                for factor, weight in active.items():
                    code_weights[factor] = (
                        code_weights.get(factor, 0.0)
                        + 0.75 * group_weight * weight
                    )
        scores.loc[index, "sector_custom_score"] = sector_custom

    common_total = pd.Series(0.0, index=scores.index)
    for group, group_weight in COMMON_GROUP_WEIGHTS.items():
        configured = COMMON_FACTOR_WEIGHTS[group]
        group_score = pd.Series(0.0, index=scores.index)
        valid_weight = pd.Series(0.0, index=scores.index)
        for factor, weight in configured.items():
            values = scores[f"_common_score_{factor}"]
            group_score += values.fillna(0.0) * weight
            valid_weight += values.notna().astype(float) * weight
            for row in scores[["code", "sector"]].itertuples(index=False):
                if enabled[(row.sector, factor)]:
                    code_weights = combined_weights_by_code.setdefault(row.code, {})
                    code_weights[factor] = (
                        code_weights.get(factor, 0.0)
                        + 0.25 * group_weight * weight
                    )
        group_score.loc[valid_weight < config.min_group_coverage] = 0.0
        scores[f"common_{group}_score"] = group_score
        scores[f"common_{group}_coverage"] = valid_weight
        common_total += group_score * group_weight
    scores["common_score"] = common_total
    scores["composite_score"] = (
        0.75 * scores["sector_custom_score"] + 0.25 * scores["common_score"]
    ).clip(-1.0, 1.0)

    # Expose a competition-horizon alpha view without changing the established
    # composite formula. Risk remains a separate input for the later strategy
    # skill instead of being mixed into expected-return ranking.
    scores["sector_alpha_score"] = 0.0
    for sector, index in scores.groupby("sector").groups.items():
        alpha_groups = {
            group: weight
            for group, weight in GROUP_WEIGHTS[sector].items()
            if group != "risk_liquidity" and weight > 0
        }
        alpha_total = sum(alpha_groups.values())
        for group, weight in alpha_groups.items():
            scores.loc[index, "sector_alpha_score"] += (
                scores.loc[index, f"{group}_score"] * weight / alpha_total
            )
    common_alpha_groups = {
        group: weight
        for group, weight in COMMON_GROUP_WEIGHTS.items()
        if group != "risk_liquidity" and weight > 0
    }
    common_alpha_total = sum(common_alpha_groups.values())
    scores["common_alpha_score"] = sum(
        scores[f"common_{group}_score"] * weight / common_alpha_total
        for group, weight in common_alpha_groups.items()
    )
    scores["base_alpha_score_20d"] = (
        0.75 * scores["sector_alpha_score"]
        + 0.25 * scores["common_alpha_score"]
    ).clip(-1.0, 1.0)
    diagnostic_alpha_component = sum(
        scores[f"score_{factor}"].fillna(0.0) * weight
        for factor, weight in ALPHA_20D_DIAGNOSTIC_WEIGHTS.items()
    )
    scores["alpha_score_20d"] = (
        BASE_ALPHA_20D_WEIGHT * scores["base_alpha_score_20d"]
        + diagnostic_alpha_component
    ).clip(-1.0, 1.0)
    scores["risk_control_score"] = scores["risk_liquidity_score"].clip(-1.0, 1.0)

    alpha_weights_by_code: dict[str, dict[str, float]] = {}
    for row in scores[["code", "sector"]].itertuples(index=False):
        alpha_weights: dict[str, float] = {}
        sector_alpha_groups = {
            group: weight
            for group, weight in GROUP_WEIGHTS[row.sector].items()
            if group != "risk_liquidity" and weight > 0
        }
        sector_alpha_total = sum(sector_alpha_groups.values())
        for group, group_weight in sector_alpha_groups.items():
            for factor, factor_weight in effective_weights[row.sector][group].items():
                alpha_weights[factor] = alpha_weights.get(factor, 0.0) + (
                    0.75
                    * group_weight
                    / sector_alpha_total
                    * factor_weight
                )
        for group, group_weight in common_alpha_groups.items():
            for factor, factor_weight in COMMON_FACTOR_WEIGHTS[group].items():
                alpha_weights[factor] = alpha_weights.get(factor, 0.0) + (
                    0.25
                    * group_weight
                    / common_alpha_total
                    * factor_weight
                )
        alpha_weights = {
            factor: weight * BASE_ALPHA_20D_WEIGHT
            for factor, weight in alpha_weights.items()
        }
        for factor, weight in ALPHA_20D_DIAGNOSTIC_WEIGHTS.items():
            alpha_weights[factor] = alpha_weights.get(factor, 0.0) + weight
        alpha_weights_by_code[row.code] = alpha_weights

    coverage_rows: list[dict] = []
    factor_coverage: dict[str, float] = {}
    alpha_factor_coverage: dict[str, float] = {}
    alpha_factor_freshness: dict[str, float] = {}
    for row_index, row in scores.iterrows():
        code = row["code"]
        sector = row["sector"]
        weights = combined_weights_by_code.get(code, {})
        total_weight = sum(weights.values())
        available_weight = 0.0
        alpha_weights = alpha_weights_by_code.get(code, {})
        alpha_total_weight = sum(alpha_weights.values())
        alpha_available_weight = 0.0
        alpha_weighted_freshness = 0.0
        alpha_freshness_weight = 0.0
        for factor in factors:
            applicable = _factor_applicable(sector, factor)
            value = row[factor]
            observation = event_observations.get(code, {}).get(factor)
            if not applicable:
                status = "not_applicable"
            elif not enabled[(sector, factor)]:
                status = "disabled_low_sector_coverage"
            elif pd.notna(value):
                status = (
                    "event_not_triggered"
                    if factor in EVENT_FACTORS and observation == 0
                    else "available"
                )
            else:
                status = "true_missing"
            weight = weights.get(factor, 0.0)
            alpha_weight = alpha_weights.get(factor, 0.0)
            factor_freshness = _factor_freshness_days(row, factor)
            if status in {"available", "event_not_triggered"}:
                available_weight += weight
                alpha_available_weight += alpha_weight
                alpha_weighted_freshness += alpha_weight * factor_freshness
                alpha_freshness_weight += alpha_weight
            coverage_rows.append(
                {
                    "formation_date": row["formation_date"],
                    "code": code,
                    "sector": sector,
                    "factor": factor,
                    "raw_value": value,
                    "status": status,
                    "event_observed": observation,
                    "effective_weight": weight,
                    "alpha_effective_weight": alpha_weight,
                    "factor_freshness_days": factor_freshness,
                    "sector_coverage": coverage_rates[sector].get(factor),
                }
            )
        factor_coverage[code] = (
            available_weight / total_weight if total_weight > 0 else 0.0
        )
        alpha_factor_coverage[code] = (
            alpha_available_weight / alpha_total_weight
            if alpha_total_weight > 0
            else 0.0
        )
        alpha_factor_freshness[code] = (
            alpha_weighted_freshness / alpha_freshness_weight
            if alpha_freshness_weight > 0
            else 365.0
        )
    scores["factor_coverage"] = scores["code"].map(factor_coverage)
    scores["alpha_factor_coverage"] = scores["code"].map(alpha_factor_coverage)

    freshness_days: list[float] = []
    alpha_freshness_days: list[float] = []
    for row in scores.itertuples(index=False):
        price_date = getattr(row, "latest_price_date", pd.NaT)
        price_age = (
            max(0.0, float((row.formation_date - price_date).days))
            if pd.notna(price_date)
            else np.nan
        )
        candidates = [price_age] if np.isfinite(price_age) else []
        for column in ("financial_freshness_days", "analyst_freshness_days"):
            value = getattr(row, column, np.nan)
            if pd.notna(value) and value >= 0:
                candidates.append(float(value))
        conservative_freshness = max(candidates) if candidates else 365.0
        freshness_days.append(float(conservative_freshness))
        alpha_freshness_days.append(
            float(alpha_factor_freshness.get(row.code, 365.0))
        )
    scores["data_freshness_days"] = freshness_days
    scores["alpha_data_freshness_days"] = alpha_freshness_days
    freshness_score = np.exp(-scores["data_freshness_days"] / 365.0)
    scores["confidence_score"] = (
        0.7 * scores["factor_coverage"] + 0.3 * freshness_score
    ).clip(0.0, 1.0)
    alpha_freshness_score = np.exp(
        -scores["alpha_data_freshness_days"] / 365.0
    )
    scores["alpha_confidence_score"] = (
        0.7 * scores["alpha_factor_coverage"]
        + 0.3 * alpha_freshness_score
    ).clip(0.0, 1.0)
    scores["eligible_flag"] = (
        scores["alpha_score_20d"].notna()
        & scores["volatility_60"].notna()
        & (scores["alpha_confidence_score"] >= config.confidence_threshold)
        & scores["tradable_on_formation_date"].fillna(False)
    )

    def exclusion_reason(row: pd.Series) -> str:
        reasons = []
        if pd.isna(row["alpha_score_20d"]):
            reasons.append("missing_alpha_score_20d")
        if pd.isna(row["volatility_60"]):
            reasons.append("insufficient_risk_window")
        if row["alpha_confidence_score"] < config.confidence_threshold:
            reasons.append("low_alpha_confidence")
        if bool(row.get("current_suspension_flag", False)):
            reasons.append("suspended_on_formation_date")
        elif not bool(row.get("formation_date_price_available", False)):
            reasons.append("unexplained_missing_formation_price")
        return ";".join(reasons)

    scores["exclusion_reasons"] = scores.apply(exclusion_reason, axis=1)
    scores["rank"] = (
        scores["composite_score"].rank(ascending=False, method="min").astype("Int64")
    )
    scores["sector_rank"] = (
        scores.groupby("sector")["composite_score"]
        .rank(ascending=False, method="min")
        .astype("Int64")
    )
    scores["alpha_rank_20d"] = (
        scores["alpha_score_20d"].rank(ascending=False, method="min").astype("Int64")
    )
    scores["sector_alpha_rank_20d"] = (
        scores.groupby("sector")["alpha_score_20d"]
        .rank(ascending=False, method="min")
        .astype("Int64")
    )

    raw_columns = {}
    for factor in RAW_FACTOR_COLUMNS:
        if factor in scores:
            raw_columns[f"raw_{factor}"] = scores[factor]
    scores = pd.concat(
        [scores, pd.DataFrame(raw_columns, index=scores.index)], axis=1
    )
    scores = scores.drop(
        columns=[column for column in scores if column.startswith("_common_score_")]
    )
    scores = scores.sort_values(
        ["alpha_rank_20d", "code"],
        na_position="last",
    ).reset_index(drop=True)
    return scores, pd.DataFrame(coverage_rows), {
        "effective_factor_weights": effective_weights,
        "disabled_factor_reasons": disabled_reasons,
        "sector_factor_coverage": coverage_rates,
    }


FACTOR_FORMULAS = {
    "earnings_yield_ttm": "eps_ttm_report_capital * paid_in_capital / market_cap_cny",
    "book_to_price": "parent_equity / market_cap_cny",
    "sales_to_price_ttm": "total_revenue_per_share_ttm * paid_in_capital / market_cap_cny",
    "forward_earnings_yield": "analyst_consensus_eps / current_close",
    "dividend_yield_ttm": "TRD_Cptl CA amount announced over 365d / current_close; CD_Dividend only when no TRD_Cptl cash history",
    "capital_distribution_yield_365d": "TRD_Cptl CA distribution_amount_per_share announced over 365d / current_close",
    "roe_stability_8q": "-std(last 8 announced-quarter ROE observations)",
    "earnings_stability_8q": "-std(last 8 available parent-profit YoY observations)",
    "momentum_5": "adjusted_close[t] / adjusted_close[t-5] - 1",
    "momentum_10": "adjusted_close[t] / adjusted_close[t-10] - 1",
    "momentum_acceleration_5_20": "momentum_5 - momentum_20",
    "excess_momentum_20": "stock momentum_20 - benchmark momentum_20",
    "sector_excess_mom_20": "stock momentum_20 - sector equal-weight momentum_20",
    "sector_excess_amount_ratio_5_20": "stock amount_ratio_5_20 - sector median amount_ratio_5_20",
    "price_volume_corr_20": "corr(daily_total_return, change(log1p(amount))), 20 days",
    "residual_momentum_20": "sum(stock_return - beta_60 * benchmark_return, last 20 days)",
    "price_breakout_20": "adjusted_close[t] / max(adjusted_close[t-20:t-1]) - 1",
    "amount_ratio_5_20": "mean(amount, 5) / mean(amount, 20) - 1",
    "turnover_change_5_20": "mean(turnover, 5) / mean(turnover, 20) - 1",
    "volatility_20": "std(daily_total_return, 20) * sqrt(252)",
    "downside_volatility_20": "std(negative daily_total_return, 20) * sqrt(252)",
    "momentum_60_skip5": "adjusted_close[t-5] / adjusted_close[t-60] - 1",
    "momentum_120_skip5": "adjusted_close[t-5] / adjusted_close[t-120] - 1",
    "excess_momentum_60_skip5": "stock momentum_60_skip5 - benchmark momentum_60_skip5",
    "excess_momentum_120_skip5": "stock momentum_120_skip5 - benchmark momentum_120_skip5",
    "residual_momentum_120": "sum(stock_return - beta_120 * benchmark_return, t-120:t-5)",
    "volatility_60": "std(daily_total_return, 60) * sqrt(252)",
    "downside_volatility_60": "std(negative daily_total_return, 60) * sqrt(252)",
    "max_drawdown_120": "maximum drawdown of 120-day total-return NAV",
    "beta_benchmark_120": "cov(stock_return, benchmark_return) / var(benchmark_return)",
    "benchmark_corr_120": "corr(stock_return, benchmark_return), 120 days",
    "idio_volatility_120": "std(stock_return - beta * benchmark_return) * sqrt(252)",
    "amihud_20": "mean(abs(return) / (amount_cny + eps), 20)",
    "liquidity_20": "log1p(mean(amount_cny, 20))",
    "eps_revision_90d": "symmetric change in same-target EPS consensus versus 90d ago",
    "eps_revision_20d": "symmetric change in same-target EPS consensus versus 20 calendar days ago",
    "eps_revision_40d": "symmetric change in same-target EPS consensus versus 40 calendar days ago",
    "eps_revision_decay_20d": "20d half-life weighted same-target EPS consensus change over 20d",
    "eps_revision_decay_40d": "40d half-life weighted same-target EPS consensus change over 40d",
    "profit_revision_90d": "symmetric change in same-target parent-profit consensus versus 90d ago",
    "profit_revision_20d": "symmetric change in same-target parent-profit consensus versus 20 calendar days ago",
    "profit_revision_40d": "symmetric change in same-target parent-profit consensus versus 40 calendar days ago",
    "profit_revision_decay_20d": "20d half-life weighted parent-profit consensus change over 20d",
    "profit_revision_decay_40d": "40d half-life weighted parent-profit consensus change over 40d",
    "report_attention_change_20d": "unique report count in last 20d versus previous 20d",
    "report_attention_change_40d": "unique report count in last 40d versus previous 40d",
    "report_attention_decay_20d": "sum of unique-report recency weights with 20d half-life",
    "report_attention_decay_40d": "sum of unique-report recency weights with 40d half-life",
    "target_price_upside_decay_20d": "20d half-life weighted target-price midpoint / close - 1",
    "target_price_upside_decay_40d": "40d half-life weighted target-price midpoint / close - 1",
    "revenue_revision_90d": "symmetric change in same-target revenue consensus versus 90d ago",
    "performance_forecast_event": "0.7 * event-type score + 0.3 * tanh(growth midpoint), time-decayed",
    "order_imbalance_20": "sum(active buy - active sell) / sum(active buy + active sell)",
    "order_imbalance_5": "5d sum(active buy - active sell) / sum(active buy + active sell)",
    "order_imbalance_10": "10d sum(active buy - active sell) / sum(active buy + active sell)",
    "order_imbalance_decay_5d": "EWM daily order imbalance over 20d with 5d half-life",
    "large_trade_net_buy_20": "mean(large active-buy ratio - large active-sell ratio)",
}


def _lineage_payload(
    field_maps: Mapping[str, Mapping[str, str]], factors: set[str]
) -> dict:
    canonical: dict[str, list[dict]] = {}
    for filename, mapping in field_maps.items():
        for source_field, canonical_name in mapping.items():
            canonical.setdefault(canonical_name, []).append(
                {"source_table": filename, "source_field": source_field}
            )
    factor_lineage = {}
    for factor in sorted(factors):
        factor_lineage[factor] = {
            "direction": "higher_is_better"
            if FACTOR_DIRECTIONS.get(factor, 1) > 0
            else "lower_is_better",
            "formula": FACTOR_FORMULAS.get(factor, "direct canonical field or documented component"),
            "effective_date_rule": (
                "daily observation date <= formation_date"
                if factor
                in {
                    "momentum_5",
                    "momentum_10",
                    "momentum_20",
                    "momentum_acceleration_5_20",
                    "excess_momentum_20",
                    "sector_excess_mom_20",
                    "sector_excess_amount_ratio_5_20",
                    "price_volume_corr_20",
                    "residual_momentum_20",
                    "price_breakout_20",
                    "amount_ratio_5_20",
                    "turnover_change_5_20",
                    "volatility_20",
                    "downside_volatility_20",
                    "order_imbalance_5",
                    "order_imbalance_10",
                    "order_imbalance_decay_5d",
                    "momentum_60_skip5",
                    "momentum_120_skip5",
                    "excess_momentum_60_skip5",
                    "excess_momentum_120_skip5",
                    "residual_momentum_120",
                    "volatility_60",
                    "downside_volatility_60",
                    "max_drawdown_120",
                    "beta_benchmark_120",
                    "benchmark_corr_120",
                    "idio_volatility_120",
                    "amihud_20",
                    "liquidity_20",
                }
                else "source availability mapped conservatively to next trading day"
            ),
        }
    return {
        "canonical_fields": canonical,
        "factors": factor_lineage,
        "excluded_leakage_fields": [
            "AF_Bench.ForecastAccuracy",
            "AF_Bench.ForecastOptimism",
            "AF_ANAFOREFEATURE.RelativeAccuracy",
            "AF_ANAFOREFEATURE.RelativeOptimism",
        ],
    }


def _merge_factor_frames(base: pd.DataFrame, *frames: pd.DataFrame) -> pd.DataFrame:
    result = base.copy()
    for frame in frames:
        if frame.empty:
            continue
        if frame["code"].duplicated().any():
            raise ValueError("factor component returned duplicate stock codes")
        new_columns = [
            column for column in frame.columns if column == "code" or column not in result
        ]
        result = result.merge(
            frame[new_columns], on="code", how="left", validate="one_to_one"
        )
    return result


def _price_integrity(prices: pd.DataFrame) -> dict:
    ordered = prices.sort_values(["code", "date"]).copy()
    implied = ordered.groupby("code")["adjusted_close_total_return"].pct_change()
    observed = pd.to_numeric(ordered["daily_total_return"], errors="coerce")
    difference = (implied - observed).abs().replace([np.inf, -np.inf], np.nan).dropna()
    positive_adjusted_price = bool(
        (ordered["adjusted_close_total_return"].dropna() > 0).all()
    )
    return {
        "adjusted_price_positive": positive_adjusted_price,
        "max_total_return_adjusted_price_difference": (
            float(difference.max()) if len(difference) else None
        ),
        "return_adjusted_price_consistent_1e_5": bool(
            difference.empty or difference.max() <= 1e-5
        ),
    }


def _validate_results(
    scores: pd.DataFrame,
    coverage: pd.DataFrame,
    universe: pd.DataFrame,
    prices: pd.DataFrame,
    benchmark: Mapping,
    event_meta: Mapping,
    financial_meta: Mapping,
    source_as_of_audit: Mapping,
) -> dict:
    numeric = scores.select_dtypes(include=[np.number])
    no_infinite = not np.isinf(numeric.to_numpy(dtype=float, na_value=np.nan)).any()
    group_weight_checks = {
        sector: abs(sum(weights.values()) - 1.0) < 1e-12
        for sector, weights in GROUP_WEIGHTS.items()
    }
    factor_weight_checks = {
        sector: {
            group: (
                abs(sum(_expand_weights(weights).values()) - 1.0) < 1e-12
                if weights
                else GROUP_WEIGHTS[sector][group] == 0
            )
            for group, weights in groups.items()
        }
        for sector, groups in SECTOR_FACTOR_WEIGHTS.items()
    }
    finance_forbidden = {
        "gross_margin_ttm",
        "roic",
        "asset_liability_ratio",
        "ocf_to_current_liability",
        "ocf_to_total_liability",
        "cash_to_profit_ttm",
    }
    finance_coverage = coverage[
        (coverage["sector"] == SECTOR_FINANCE)
        & coverage["factor"].isin(finance_forbidden)
    ]
    finance_disabled = bool(
        finance_coverage.empty
        or finance_coverage["status"].eq("not_applicable").all()
    )
    score_columns = [
        column
        for column in scores
        if column.startswith("score_")
        or column
        in {
            "sector_custom_score",
            "common_score",
            "composite_score",
            "sector_alpha_score",
            "common_alpha_score",
            "base_alpha_score_20d",
            "alpha_score_20d",
            "risk_control_score",
        }
    ]
    score_range = bool(
        all(
            scores[column].dropna().between(-1.0000001, 1.0000001).all()
            for column in score_columns
        )
    )
    checks = {
        "universe_exactly_49": len(scores) == 49,
        "universe_equals_trd_co": set(scores["code"]) == set(universe["code"]),
        "six_digit_codes": bool(scores["code"].str.fullmatch(r"\d{6}").all()),
        "unique_formation_date_code": not scores.duplicated(
            ["formation_date", "code"]
        ).any(),
        "no_infinite_numeric_values": bool(no_infinite),
        "score_range_minus1_plus1": score_range,
        "all_sector_group_weights_sum_to_one": all(group_weight_checks.values()),
        "all_enabled_group_factor_weights_sum_to_one": all(
            all(groups.values()) for groups in factor_weight_checks.values()
        ),
        "finance_forbidden_factors_not_applicable": finance_disabled,
        "empty_special_treatment_maps_to_zero": bool(
            event_meta["empty_special_treatment_maps_to_zero"]
        ),
        "benchmark_not_silently_fallback": bool(
            not benchmark["fallback_used"]
            or benchmark["validation"].get("fallback_authorized", False)
        ),
        "composite_available_for_all_stocks": scores["composite_score"].notna().all(),
        "alpha_available_for_all_stocks": scores["alpha_score_20d"].notna().all(),
        "alpha_confidence_range_zero_one": bool(
            scores["alpha_confidence_score"].between(0.0, 1.0).all()
        ),
        "latest_stock_price_not_after_formation": bool(
            (
                pd.to_datetime(scores["latest_price_date"])
                <= pd.to_datetime(scores["formation_date"])
            ).all()
        ),
        "tradability_partition_consistent": bool(
            scores["tradable_on_formation_date"].fillna(False).eq(
                scores["formation_date_price_available"].fillna(False)
                & ~scores["current_suspension_flag"].fillna(False)
            ).all()
        ),
        "unexplained_price_gap_definition_consistent": bool(
            scores["unexplained_formation_price_missing"].fillna(False).eq(
                ~scores["formation_date_price_available"].fillna(False)
                & ~scores["current_suspension_flag"].fillna(False)
            ).all()
        ),
        "untradable_stocks_are_ineligible": bool(
            ~(
                ~scores["tradable_on_formation_date"].fillna(False)
                & scores["eligible_flag"].fillna(False)
            ).any()
        ),
        "no_future_source_rows_used": bool(source_as_of_audit["passed"]),
        "no_future_capital_distribution_rows_used": (
            financial_meta["capital_distribution"]["future_rows_used"] == 0
        ),
        "financial_market_cap_unit_valid": (
            financial_meta["market_cap_unit_ratio_median"] is None
            or 0.5
            <= financial_meta["market_cap_unit_ratio_median"]
            <= 2.0
        ),
    }
    price_checks = _price_integrity(prices)
    checks.update(price_checks)
    required = [
        "universe_exactly_49",
        "universe_equals_trd_co",
        "six_digit_codes",
        "unique_formation_date_code",
        "no_infinite_numeric_values",
        "score_range_minus1_plus1",
        "all_sector_group_weights_sum_to_one",
        "all_enabled_group_factor_weights_sum_to_one",
        "finance_forbidden_factors_not_applicable",
        "empty_special_treatment_maps_to_zero",
        "benchmark_not_silently_fallback",
        "composite_available_for_all_stocks",
        "alpha_available_for_all_stocks",
        "alpha_confidence_range_zero_one",
        "latest_stock_price_not_after_formation",
        "tradability_partition_consistent",
        "unexplained_price_gap_definition_consistent",
        "untradable_stocks_are_ineligible",
        "no_future_source_rows_used",
        "no_future_capital_distribution_rows_used",
        "financial_market_cap_unit_valid",
        "adjusted_price_positive",
        "return_adjusted_price_consistent_1e_5",
    ]
    passed = all(bool(checks[key]) for key in required)
    return {
        "passed": passed,
        "validation_scope": "engineering_and_point_in_time_integrity_only",
        "investment_predictive_power_evaluated": False,
        "checks": checks,
        "group_weight_checks": group_weight_checks,
        "factor_weight_checks": factor_weight_checks,
        "benchmark_validation": benchmark["validation"],
        "source_as_of_audit": source_as_of_audit,
        "stock_count": int(len(scores)),
        "eligible_count": int(scores["eligible_flag"].sum()),
        "coverage_status_counts": coverage["status"].value_counts().to_dict(),
    }


def _json_default(value):
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    if pd.isna(value):
        return None
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def _clean_json(value):
    if isinstance(value, Mapping):
        return {str(key): _clean_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_clean_json(item) for item in value]
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return None if pd.isna(value) else pd.Timestamp(value).isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if value is pd.NA or value is pd.NaT:
        return None
    return value


def _write_json(path: Path, payload: Mapping) -> None:
    path.write_text(
        json.dumps(
            _clean_json(payload),
            ensure_ascii=False,
            indent=2,
            default=_json_default,
            allow_nan=False,
        ),
        encoding="utf-8",
    )


def validate_and_write(
    output: Path,
    scores: pd.DataFrame,
    coverage: pd.DataFrame,
    summary: dict,
    lineage: dict,
    validation: dict,
) -> None:
    output.mkdir(parents=True, exist_ok=True)
    required_first = [
        "formation_date",
        "code",
        "name",
        "sector",
        "detailed_industry",
        "benchmark_code",
        "benchmark_return",
        "benchmark_fallback_used",
        "valuation_score",
        "profitability_quality_score",
        "growth_score",
        "shareholder_return_score",
        "technical_score",
        "sentiment_score",
        "risk_liquidity_score",
        "sector_custom_score",
        "common_score",
        "composite_score",
        "sector_alpha_score",
        "common_alpha_score",
        "base_alpha_score_20d",
        "alpha_score_20d",
        "risk_control_score",
        "factor_coverage",
        "confidence_score",
        "alpha_factor_coverage",
        "alpha_confidence_score",
        "data_freshness_days",
        "alpha_data_freshness_days",
        "latest_price_date",
        "price_staleness_trading_days",
        "formation_date_price_available",
        "current_suspension_flag",
        "unexplained_formation_price_missing",
        "tradable_on_formation_date",
        "rank",
        "sector_rank",
        "alpha_rank_20d",
        "sector_alpha_rank_20d",
        "eligible_flag",
        "exclusion_reasons",
        "volatility_60",
        "max_drawdown_120",
        "beta_benchmark_120",
        "benchmark_corr_120",
        "excess_momentum_60_skip5",
        "excess_momentum_120_skip5",
        "residual_momentum_120",
        "benchmark_momentum_20",
        "benchmark_momentum_60",
        "benchmark_volatility_20",
        "market_regime",
    ]
    missing = [column for column in required_first if column not in scores]
    if missing:
        raise ValueError(f"factor output missing required columns: {missing}")
    ordered = required_first + sorted(
        column for column in scores.columns if column not in required_first
    )
    scores[ordered].to_parquet(output / "factor_scores_new.parquet", index=False)
    coverage.to_csv(
        output / "factor_coverage_new.csv", index=False, encoding="utf-8-sig"
    )
    _write_json(output / "factor_summary_new.json", summary)
    _write_json(output / "factor_lineage_new.json", lineage)
    _write_json(output / "factor_validation_new.json", validation)
    if not validation["passed"]:
        failed = [
            name for name, passed in validation["checks"].items() if passed is False
        ]
        raise ValueError(f"factor validation failed: {failed}")


def run_factor_skill(
    data_dir: Path,
    formation_date: str | pd.Timestamp,
    output: Path,
    *,
    benchmark_code: str = "000300",
    benchmark_fallback: Literal["error", "pool_loo"] = "error",
    sector_map: Mapping[str, str] | None = None,
    field_map: Mapping[str, Mapping[str, str]] | None = None,
    config: FactorConfig | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Run the canonical PIT factor engine and write all auditable artifacts."""
    if benchmark_fallback not in {"error", "pool_loo"}:
        raise ValueError("benchmark_fallback must be 'error' or 'pool_loo'")
    config = config or FactorConfig()
    formation_date = pd.Timestamp(formation_date).normalize()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)

    sources, universe, load_meta, field_maps = load_and_validate_sources(
        Path(data_dir),
        field_map=field_map,
        sector_map=sector_map,
    )
    all_prices = sources["TRD_Dalyr.csv"]
    if formation_date > all_prices["date"].max():
        raise ValueError(
            f"formation date {formation_date.date()} exceeds last stock date "
            f"{all_prices['date'].max().date()}"
        )
    trading_dates = pd.DatetimeIndex(all_prices["date"].dropna().unique())
    effective_sources, effective_meta = build_effective_dates(sources, trading_dates)
    pit_sources, source_as_of_audit = filter_sources_as_of(
        effective_sources,
        formation_date,
    )
    prices = pit_sources["TRD_Dalyr.csv"]
    base, snapshot_meta = build_pit_snapshot(
        pit_sources,
        universe,
        formation_date,
        suspension_source=sources.get("TSR_Stkstat.csv", pd.DataFrame()),
    )
    benchmark = compute_benchmark_context(
        pit_sources,
        prices,
        formation_date,
        benchmark_code,
        benchmark_fallback,
        config,
    )
    common = compute_common_factors(
        prices, base, benchmark, formation_date, config
    )
    fundamentals, financial_meta = compute_fundamentals(
        pit_sources, base, formation_date, config
    )
    analysts, analyst_meta = compute_analyst_factors(
        pit_sources, base, formation_date, config
    )
    events, event_meta, event_observations = compute_event_factors(
        pit_sources, prices, base, formation_date, config
    )
    raw = _merge_factor_frames(base, common, fundamentals, analysts, events)
    raw["formation_date"] = formation_date
    scores, coverage, scoring_meta = score_by_sector(
        raw, event_observations, config
    )
    validation = _validate_results(
        scores,
        coverage,
        universe,
        prices,
        benchmark,
        event_meta,
        financial_meta,
        source_as_of_audit,
    )
    factors = _all_scored_factors()
    ranking_columns = [
        "code",
        "name",
        "sector",
        "composite_score",
        "alpha_score_20d",
        "rank",
        "alpha_rank_20d",
        "confidence_score",
        "alpha_confidence_score",
    ]
    alpha_ordered = scores.sort_values(
        ["alpha_rank_20d", "code"],
        na_position="last",
    )
    composite_ordered = scores.sort_values(
        ["rank", "code"],
        na_position="last",
    )
    summary = {
        "factor_version": "pit_sector_20d_v4",
        "formation_date": formation_date.date().isoformat(),
        "stock_count": int(len(scores)),
        "sector_count": int(scores["sector"].nunique()),
        "sector_counts": scores["sector"].value_counts().sort_index().to_dict(),
        "benchmark_code_requested": benchmark["requested_code"],
        "benchmark_code": benchmark["benchmark_code"],
        "benchmark_fallback_used": bool(benchmark["fallback_used"]),
        "market_context": {
            "benchmark_return": benchmark["benchmark_return"],
            "benchmark_momentum_20": benchmark["benchmark_momentum_20"],
            "benchmark_momentum_60": benchmark["benchmark_momentum_60"],
            "benchmark_volatility_20": benchmark["benchmark_volatility_20"],
            "benchmark_drawdown_120": benchmark["benchmark_drawdown_120"],
            "market_regime": benchmark["market_regime"],
        },
        "score_formula": {
            "sector_custom_score_weight": 0.75,
            "common_score_weight": 0.25,
            "base_alpha_score_20d": (
                "0.75 * sector alpha excluding risk + "
                "0.25 * common alpha excluding risk"
            ),
            "alpha_score_20d": (
                "base_alpha_score_20d"
                if not ALPHA_20D_DIAGNOSTIC_WEIGHTS
                else (
                    f"{BASE_ALPHA_20D_WEIGHT:.2f} * base_alpha_score_20d + "
                    + " + ".join(
                        f"{weight:.2f} * score_{factor}"
                        for factor, weight in ALPHA_20D_DIAGNOSTIC_WEIGHTS.items()
                    )
                )
            ),
            "admitted_diagnostic_weights": ALPHA_20D_DIAGNOSTIC_WEIGHTS,
            "diagnostic_policy": (
                "research-only until BH-FDR and nested walk-forward admission pass"
            ),
            "common_alpha_score": (
                "(0.45 * common technical + 0.20 * common sentiment) / 0.65; "
                "risk_liquidity excluded"
            ),
        },
        "configured_group_weights": GROUP_WEIGHTS,
        "common_group_weights": COMMON_GROUP_WEIGHTS,
        "effective_weights": GROUP_WEIGHTS,
        "available_factors": sorted(factors),
        "unavailable_groups": [],
        "fundamental_note": (
            "Financial factors use announcement-date PIT snapshots; no unavailable "
            "fundamental is invented or filled with a cross-sectional median."
        ),
        "shareholder_return_note": (
            "TRD_Cptl.csv CA records are the primary announced cash-distribution "
            "source; SD records remain diagnostics, and CD_Dividend.csv is used "
            "only when a stock has no available TRD_Cptl cash history."
        ),
        "scoring": scoring_meta,
        "coverage": {
            "mean_factor_coverage": float(scores["factor_coverage"].mean()),
            "min_factor_coverage": float(scores["factor_coverage"].min()),
            "mean_confidence_score": float(scores["confidence_score"].mean()),
            "mean_alpha_factor_coverage": float(
                scores["alpha_factor_coverage"].mean()
            ),
            "min_alpha_factor_coverage": float(
                scores["alpha_factor_coverage"].min()
            ),
            "mean_alpha_confidence_score": float(
                scores["alpha_confidence_score"].mean()
            ),
            "eligible_count": int(scores["eligible_flag"].sum()),
            "status_counts": coverage["status"].value_counts().to_dict(),
        },
        "top_ranked_by": "alpha_score_20d",
        "top_ranked": alpha_ordered[ranking_columns]
        .head(10)
        .to_dict("records"),
        "bottom_ranked": alpha_ordered[ranking_columns]
        .tail(10)
        .to_dict("records"),
        "top_alpha_ranked_20d": alpha_ordered[ranking_columns]
        .head(10)
        .to_dict("records"),
        "bottom_alpha_ranked_20d": alpha_ordered[ranking_columns]
        .tail(10)
        .to_dict("records"),
        "top_composite_ranked": composite_ordered[ranking_columns]
        .head(10)
        .to_dict("records"),
        "bottom_composite_ranked": composite_ordered[ranking_columns]
        .tail(10)
        .to_dict("records"),
        "diagnostics": {
            "load": load_meta,
            "effective_dates": effective_meta,
            "source_as_of": source_as_of_audit,
            "snapshot": snapshot_meta,
            "financial": financial_meta,
            "analyst": analyst_meta,
            "events": event_meta,
        },
        "validation_status": {
            "engineering_validation_passed": bool(validation["passed"]),
            "engineering_validation_scope": validation["validation_scope"],
            "investment_evidence_status": "not_evaluated_in_live_factor_run",
            "investment_evidence_artifact": "rolling_alpha_validation.json",
        },
        "config": asdict(config),
        "artifacts": [
            "factor_scores_new.parquet",
            "factor_summary_new.json",
            "factor_lineage_new.json",
            "factor_coverage_new.csv",
            "factor_validation_new.json",
        ],
    }
    lineage = _lineage_payload(field_maps, factors | {"quick_report_revision"})
    validate_and_write(output, scores, coverage, summary, lineage, validation)
    return scores, summary


def _newey_west_mean_t(values: pd.Series) -> tuple[float | None, int]:
    clean = pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=float)
    count = len(clean)
    if count < 3:
        return None, 0
    centered = clean - clean.mean()
    lag = max(1, int(math.floor(4.0 * (count / 100.0) ** (2.0 / 9.0))))
    lag = min(lag, count - 1)
    long_run_variance = float(np.dot(centered, centered) / count)
    for offset in range(1, lag + 1):
        covariance = float(
            np.dot(centered[offset:], centered[:-offset]) / count
        )
        long_run_variance += (
            2.0 * (1.0 - offset / (lag + 1.0)) * covariance
        )
    standard_error = math.sqrt(max(long_run_variance, 0.0) / count)
    statistic = float(clean.mean() / standard_error) if standard_error > 0 else None
    return statistic, lag


def _normal_two_sided_p(statistic: float | None) -> float | None:
    if statistic is None or not np.isfinite(statistic):
        return None
    return float(math.erfc(abs(float(statistic)) / math.sqrt(2.0)))


def _benjamini_hochberg(
    p_values: Mapping[str, float | None],
) -> dict[str, float | None]:
    """Benjamini-Hochberg adjusted q-values, preserving missing values."""
    finite = sorted(
        (
            (key, float(value))
            for key, value in p_values.items()
            if value is not None and np.isfinite(value)
        ),
        key=lambda item: item[1],
    )
    count = len(finite)
    adjusted: dict[str, float | None] = {key: None for key in p_values}
    running = 1.0
    for rank_index in range(count - 1, -1, -1):
        key, value = finite[rank_index]
        rank = rank_index + 1
        running = min(running, value * count / rank)
        adjusted[key] = float(min(1.0, running))
    return adjusted


def _moving_block_mean_interval(
    values: pd.Series,
    *,
    samples: int,
    seed: int,
) -> tuple[float | None, float | None, int]:
    clean = pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=float)
    count = len(clean)
    if count < 3 or samples < 1:
        return None, None, 0
    block_length = min(count, max(2, int(round(math.sqrt(count)))))
    block_count = math.ceil(count / block_length)
    max_start = count - block_length
    generator = np.random.default_rng(seed)
    bootstrap_means = np.empty(samples, dtype=float)
    for sample_index in range(samples):
        starts = generator.integers(0, max_start + 1, size=block_count)
        sample = np.concatenate(
            [clean[start : start + block_length] for start in starts]
        )[:count]
        bootstrap_means[sample_index] = sample.mean()
    lower, upper = np.quantile(bootstrap_means, [0.025, 0.975])
    return float(lower), float(upper), block_length


def _safe_spearman(
    frame: pd.DataFrame,
    signal: str,
    target: str,
) -> float | None:
    valid = frame[[signal, target]].dropna()
    if (
        len(valid) < 3
        or valid[signal].nunique(dropna=True) < 2
        or valid[target].nunique(dropna=True) < 2
    ):
        return None
    value = valid[signal].corr(valid[target], method="spearman")
    return float(value) if pd.notna(value) else None


def _build_nested_walk_forward_alpha(
    observations: pd.DataFrame,
    diagnostic_score_columns: Mapping[str, str],
    incremental_columns: Mapping[str, str],
    *,
    minimum_periods: int = 48,
    diagnostic_weight: float = 0.10,
    max_diagnostics: int = 2,
) -> tuple[pd.Series, list[dict]]:
    """Build each period's Alpha using diagnostic decisions from earlier labels."""
    result = pd.Series(
        pd.to_numeric(observations["base_alpha_score_20d"], errors="coerce"),
        index=observations.index,
        dtype=float,
    )
    audits: list[dict] = []
    formation_values = sorted(
        pd.to_datetime(observations["formation_date"]).dropna().unique()
    )
    exit_dates = pd.to_datetime(observations["exit_date"])
    for formation_value in formation_values:
        formation_date = pd.Timestamp(formation_value)
        current_index = observations.index[
            pd.to_datetime(observations["formation_date"]).eq(formation_date)
        ]
        prior = observations.loc[exit_dates < formation_date].copy()
        candidate_stats: dict[str, dict] = {}
        p_values: dict[str, float | None] = {}
        for factor, incremental_column in incremental_columns.items():
            raw_column = diagnostic_score_columns[factor]
            period_rows: list[dict] = []
            for past_formation, past in prior.groupby(
                "formation_date", sort=True
            ):
                eligible = past[
                    past["eligible_flag"].fillna(False)
                    & past["valid_label"].fillna(False)
                ]
                period_rows.append(
                    {
                        "formation_date": pd.Timestamp(past_formation),
                        "raw_ic": _safe_spearman(
                            eligible, raw_column, "forward_return"
                        ),
                        "incremental_ic": _safe_spearman(
                            eligible, incremental_column, "forward_return"
                        ),
                    }
                )
            period_frame = pd.DataFrame(period_rows)
            if period_frame.empty:
                raw_ic = pd.Series(dtype=float)
                incremental_ic = pd.Series(dtype=float)
                positive_year_count = 0
            else:
                raw_ic = pd.to_numeric(
                    period_frame["raw_ic"], errors="coerce"
                ).dropna()
                incremental_ic = pd.to_numeric(
                    period_frame["incremental_ic"], errors="coerce"
                ).dropna()
                period_frame["year"] = pd.to_datetime(
                    period_frame["formation_date"]
                ).dt.year
                positive_year_count = int(
                    (
                        period_frame.groupby("year")["incremental_ic"]
                        .mean()
                        .dropna()
                        > 0
                    ).sum()
                )
            nw_t, _ = _newey_west_mean_t(incremental_ic)
            p_value = _normal_two_sided_p(nw_t)
            p_values[factor] = p_value
            candidate_stats[factor] = {
                "period_count": int(len(incremental_ic)),
                "raw_mean": float(raw_ic.mean()) if len(raw_ic) else None,
                "incremental_mean": (
                    float(incremental_ic.mean())
                    if len(incremental_ic)
                    else None
                ),
                "incremental_positive_ratio": (
                    float((incremental_ic > 0).mean())
                    if len(incremental_ic)
                    else 0.0
                ),
                "positive_year_count": positive_year_count,
                "newey_west_t": nw_t,
                "p_value": p_value,
            }
        q_values = _benjamini_hochberg(p_values)
        admitted = []
        for factor, stats in candidate_stats.items():
            q_value = q_values[factor]
            stats["bh_fdr_q_value"] = q_value
            if (
                stats["period_count"] >= minimum_periods
                and stats["raw_mean"] is not None
                and stats["raw_mean"] > 0
                and stats["incremental_mean"] is not None
                and stats["incremental_mean"] > 0
                and stats["incremental_positive_ratio"] >= 0.55
                and stats["positive_year_count"] >= 2
                and q_value is not None
                and q_value <= 0.10
            ):
                admitted.append(factor)
        admitted = sorted(
            admitted,
            key=lambda factor: (
                candidate_stats[factor]["bh_fdr_q_value"],
                -candidate_stats[factor]["incremental_mean"],
                factor,
            ),
        )[:max_diagnostics]
        if admitted:
            base_weight = 1.0 - diagnostic_weight * len(admitted)
            result.loc[current_index] = (
                base_weight
                * pd.to_numeric(
                    observations.loc[
                        current_index, "base_alpha_score_20d"
                    ],
                    errors="coerce",
                )
            )
            for factor in admitted:
                result.loc[current_index] += (
                    diagnostic_weight
                    * pd.to_numeric(
                        observations.loc[
                            current_index,
                            diagnostic_score_columns[factor],
                        ],
                        errors="coerce",
                    ).fillna(0.0)
                )
        audits.append(
            {
                "formation_date": formation_date.date().isoformat(),
                "prior_fully_observed_period_count": int(
                    prior["formation_date"].nunique()
                ),
                "admitted_diagnostic_factors": admitted,
            }
        )
    return result.clip(-1.0, 1.0), audits


def run_rolling_alpha_validation(
    data_dir: Path,
    output: Path,
    *,
    benchmark_code: str = "000300",
    benchmark_fallback: Literal["error", "pool_loo"] = "error",
    sector_map: Mapping[str, str] | None = None,
    field_map: Mapping[str, Mapping[str, str]] | None = None,
    config: FactorConfig | None = None,
    min_history_days: int = 252,
    horizon_days: int = 20,
    formation_step_days: int = 5,
    quantiles: int = 5,
    bootstrap_samples: int = 2000,
    random_seed: int = 20260729,
) -> dict:
    """Rebuild frequent market-calendar evidence for Alpha and diagnostics."""
    if (
        min_history_days < 1
        or horizon_days < 1
        or formation_step_days < 1
        or quantiles < 2
    ):
        raise ValueError("rolling-validation windows and quantiles must be positive")
    config = config or FactorConfig()
    data_dir = Path(data_dir)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    sources, universe, _, _ = load_and_validate_sources(
        data_dir,
        field_map=field_map,
        sector_map=sector_map,
    )
    prices = sources["TRD_Dalyr.csv"].copy()
    index_prices = sources["TRD_Index.csv"].copy()
    market_dates = pd.DatetimeIndex(
        index_prices.loc[
            index_prices["index_code"].eq(str(benchmark_code).zfill(6)),
            "date",
        ]
        .dropna()
        .unique()
    ).sort_values()
    calendar_source = f"TRD_Index.csv:{str(benchmark_code).zfill(6)}"
    if market_dates.empty:
        if benchmark_fallback != "pool_loo":
            raise ValueError(
                f"benchmark {benchmark_code} has no market calendar in TRD_Index.csv"
            )
        market_dates = pd.DatetimeIndex(
            prices["date"].dropna().unique()
        ).sort_values()
        calendar_source = "TRD_Dalyr.csv:union_stock_trading_dates"
    formation_dates = [
        pd.Timestamp(market_dates[position])
        for position in range(
            min_history_days - 1,
            len(market_dates) - horizon_days,
            formation_step_days,
        )
    ]
    if not formation_dates:
        raise ValueError("no rolling formation dates satisfy history/future windows")

    diagnostic_score_columns = {
        factor: f"score_{factor}"
        for factor in sorted(DIAGNOSTIC_FACTORS_20D)
    }
    incremental_columns = {
        factor: f"incremental_{factor}"
        for factor in sorted(DIAGNOSTIC_FACTORS_20D)
    }
    observations: list[pd.DataFrame] = []
    with tempfile.TemporaryDirectory(prefix="factor-alpha-v2-") as temp_root:
        temp_root_path = Path(temp_root)
        for formation_date in formation_dates:
            date_position = int(market_dates.searchsorted(formation_date))
            evaluation_dates = market_dates[
                date_position + 1 : date_position + 1 + horizon_days
            ]
            scores, factor_summary = run_factor_skill(
                data_dir,
                formation_date,
                temp_root_path / formation_date.date().isoformat(),
                benchmark_code=benchmark_code,
                benchmark_fallback=benchmark_fallback,
                sector_map=sector_map,
                field_map=field_map,
                config=config,
            )
            if factor_summary["factor_version"] != "pit_sector_20d_v4":
                raise ValueError("rolling validation requires pit_sector_20d_v4")
            entry = (
                prices[prices["date"] == evaluation_dates[0]]
                .set_index("code")["open_price"]
                .rename("entry_open")
            )
            exit_close = (
                prices[prices["date"] == evaluation_dates[-1]]
                .set_index("code")["close_price"]
                .rename("exit_close")
            )
            score_columns = [
                column
                for column in diagnostic_score_columns.values()
                if column in scores
            ]
            current = scores[
                [
                    "code",
                    "name",
                    "sector",
                    "eligible_flag",
                    "composite_score",
                    "base_alpha_score_20d",
                    "alpha_score_20d",
                    *score_columns,
                ]
            ].copy()
            current = current.merge(
                entry, left_on="code", right_index=True, how="left"
            ).merge(
                exit_close, left_on="code", right_index=True, how="left"
            )
            current["formation_date"] = formation_date
            current["entry_date"] = evaluation_dates[0]
            current["exit_date"] = evaluation_dates[-1]
            current["forward_return"] = (
                current["exit_close"] / current["entry_open"] - 1.0
            )
            current["valid_label"] = (
                current["entry_open"].notna()
                & current["exit_close"].notna()
                & (current["entry_open"] > 0)
                & (current["exit_close"] > 0)
            )
            for factor, score_column in diagnostic_score_columns.items():
                if score_column not in current:
                    continue
                incremental_column = incremental_columns[factor]
                current[incremental_column] = np.nan
                valid_scores = current[
                    ["base_alpha_score_20d", score_column]
                ].dropna()
                if len(valid_scores) < 3:
                    continue
                alpha_centered = (
                    valid_scores["base_alpha_score_20d"]
                    - valid_scores["base_alpha_score_20d"].mean()
                )
                diagnostic_centered = (
                    valid_scores[score_column]
                    - valid_scores[score_column].mean()
                )
                alpha_variance = float((alpha_centered**2).sum())
                beta = (
                    float(
                        (alpha_centered * diagnostic_centered).sum()
                        / alpha_variance
                    )
                    if alpha_variance > 0
                    else 0.0
                )
                current.loc[
                    valid_scores.index,
                    incremental_column,
                ] = diagnostic_centered - beta * alpha_centered
            observations.append(current)
    observation_frame = pd.concat(observations, ignore_index=True)
    (
        observation_frame["walk_forward_alpha_score_20d"],
        walk_forward_admission_audit,
    ) = _build_nested_walk_forward_alpha(
        observation_frame,
        diagnostic_score_columns,
        incremental_columns,
    )

    signals = (
        "composite_score",
        "base_alpha_score_20d",
        "alpha_score_20d",
        "walk_forward_alpha_score_20d",
        *diagnostic_score_columns.values(),
        *incremental_columns.values(),
    )
    period_metrics: list[dict] = []
    sector_metrics: list[dict] = []
    for formation_date, period in observation_frame.groupby(
        "formation_date", sort=True
    ):
        eligible_period = period[
            period["eligible_flag"].fillna(False) & period["valid_label"]
        ].copy()
        for signal in signals:
            valid = eligible_period.dropna(subset=[signal, "forward_return"]).copy()
            rank_ic = _safe_spearman(valid, signal, "forward_return")
            percentile = valid[signal].rank(method="average", pct=True)
            valid["quantile"] = (
                np.ceil(percentile * quantiles).clip(1, quantiles).astype(int)
            )
            top = valid.loc[valid["quantile"] == quantiles, "forward_return"]
            bottom = valid.loc[valid["quantile"] == 1, "forward_return"]
            spread = (
                float(top.mean() - bottom.mean())
                if len(top) and len(bottom)
                else None
            )
            period_metrics.append(
                {
                    "formation_date": formation_date.date().isoformat(),
                    "entry_date": period["entry_date"].iloc[0].date().isoformat(),
                    "exit_date": period["exit_date"].iloc[0].date().isoformat(),
                    "signal": signal,
                    "observation_count": int(len(valid)),
                    "rank_ic": rank_ic,
                    "top_quantile_return": (
                        float(top.mean()) if len(top) else None
                    ),
                    "bottom_quantile_return": (
                        float(bottom.mean()) if len(bottom) else None
                    ),
                    "top_bottom_return": spread,
                }
            )
            for sector, sector_frame in valid.groupby("sector", sort=True):
                sector_ic = _safe_spearman(
                    sector_frame,
                    signal,
                    "forward_return",
                )
                sector_metrics.append(
                    {
                        "formation_date": formation_date.date().isoformat(),
                        "signal": signal,
                        "sector": sector,
                        "observation_count": int(len(sector_frame)),
                        "rank_ic": sector_ic,
                    }
                )

    period_frame = pd.DataFrame(period_metrics)
    sector_frame = pd.DataFrame(sector_metrics)
    signal_summary: dict[str, dict] = {}
    year_summary: list[dict] = []
    sector_summary: list[dict] = []
    for signal in signals:
        signal_periods = period_frame[period_frame["signal"] == signal].copy()
        rank_ic = pd.to_numeric(signal_periods["rank_ic"], errors="coerce")
        spread = pd.to_numeric(
            signal_periods["top_bottom_return"], errors="coerce"
        )
        nw_t, nw_lag = _newey_west_mean_t(rank_ic)
        bootstrap_low, bootstrap_high, block_length = (
            _moving_block_mean_interval(
                rank_ic,
                samples=bootstrap_samples,
                seed=random_seed,
            )
        )
        signal_summary[signal] = {
            "formation_period_count": int(len(signal_periods)),
            "valid_rank_ic_period_count": int(rank_ic.notna().sum()),
            "rank_ic_mean": float(rank_ic.mean()),
            "rank_ic_std": float(rank_ic.std(ddof=1)),
            "rank_ic_ir": (
                float(rank_ic.mean() / rank_ic.std(ddof=1))
                if rank_ic.std(ddof=1) > 0
                else None
            ),
            "positive_rank_ic_ratio": float((rank_ic > 0).mean()),
            "newey_west_t": nw_t,
            "newey_west_lag": nw_lag,
            "bootstrap_ic_mean_lower_95": bootstrap_low,
            "bootstrap_ic_mean_upper_95": bootstrap_high,
            "bootstrap_block_length": block_length,
            "top_bottom_return_mean": float(spread.mean()),
            "positive_top_bottom_ratio": float((spread > 0).mean()),
            "statistically_positive_95": bool(
                bootstrap_low is not None and bootstrap_low > 0
            ),
        }
        signal_periods["year"] = pd.to_datetime(
            signal_periods["formation_date"]
        ).dt.year
        for year, current_year in signal_periods.groupby("year", sort=True):
            year_ic = pd.to_numeric(current_year["rank_ic"], errors="coerce")
            year_spread = pd.to_numeric(
                current_year["top_bottom_return"], errors="coerce"
            )
            year_summary.append(
                {
                    "signal": signal,
                    "year": int(year),
                    "formation_period_count": int(len(current_year)),
                    "rank_ic_mean": float(year_ic.mean()),
                    "positive_rank_ic_ratio": float((year_ic > 0).mean()),
                    "top_bottom_return_mean": float(year_spread.mean()),
                }
            )
        current_sectors = sector_frame[sector_frame["signal"] == signal]
        for sector, current_sector in current_sectors.groupby(
            "sector", sort=True
        ):
            sector_ic = pd.to_numeric(current_sector["rank_ic"], errors="coerce")
            sector_summary.append(
                {
                    "signal": signal,
                    "sector": sector,
                    "formation_period_count": int(len(current_sector)),
                    "rank_ic_mean": float(sector_ic.mean()),
                    "positive_rank_ic_ratio": float((sector_ic > 0).mean()),
                }
            )

    calibration_cutoff = pd.Timestamp(market_dates[-horizon_days - 1])
    calibration_period_frame = period_frame[
        pd.to_datetime(period_frame["exit_date"]) <= calibration_cutoff
    ].copy()
    calibration_period_count = int(
        calibration_period_frame["formation_date"].nunique()
    )
    minimum_admission_periods = max(
        30,
        int(0.60 * calibration_period_count),
    )
    diagnostic_factor_admission: list[dict] = []
    diagnostic_p_values: dict[str, float | None] = {}
    for factor in sorted(DIAGNOSTIC_FACTORS_20D):
        raw_signal = diagnostic_score_columns[factor]
        incremental_signal = incremental_columns[factor]
        raw_ic = pd.to_numeric(
            calibration_period_frame.loc[
                calibration_period_frame["signal"] == raw_signal,
                "rank_ic",
            ],
            errors="coerce",
        ).dropna()
        incremental_periods = calibration_period_frame[
            calibration_period_frame["signal"] == incremental_signal
        ].copy()
        incremental_ic = pd.to_numeric(
            incremental_periods["rank_ic"],
            errors="coerce",
        ).dropna()
        incremental_low, incremental_high, _ = _moving_block_mean_interval(
            incremental_ic,
            samples=bootstrap_samples,
            seed=random_seed,
        )
        incremental_nw_t, incremental_nw_lag = _newey_west_mean_t(
            incremental_ic
        )
        incremental_p_value = _normal_two_sided_p(incremental_nw_t)
        diagnostic_p_values[factor] = incremental_p_value
        incremental_periods["year"] = pd.to_datetime(
            incremental_periods["formation_date"]
        ).dt.year
        positive_year_count = int(
            (
                incremental_periods.groupby("year")["rank_ic"]
                .mean()
                .dropna()
                > 0
            ).sum()
        )
        raw_mean = float(raw_ic.mean()) if len(raw_ic) else None
        incremental_mean = (
            float(incremental_ic.mean()) if len(incremental_ic) else None
        )
        incremental_positive_ratio = (
            float((incremental_ic > 0).mean()) if len(incremental_ic) else 0.0
        )
        incremental_statistically_positive = bool(
            incremental_low is not None and incremental_low > 0
        )
        enough_periods = len(incremental_ic) >= minimum_admission_periods
        pre_fdr_admitted = bool(
            enough_periods
            and raw_mean is not None
            and raw_mean > 0
            and incremental_mean is not None
            and incremental_mean > 0
            and incremental_positive_ratio >= 0.55
            and incremental_statistically_positive
            and positive_year_count >= 2
        )
        failed_rules = []
        if not enough_periods:
            failed_rules.append("insufficient_periods")
        if not (
            raw_mean is not None
            and raw_mean > 0
        ):
            failed_rules.append("raw_rank_ic_not_positive")
        if not (
            incremental_mean is not None
            and incremental_mean > 0
        ):
            failed_rules.append("incremental_rank_ic_not_positive")
        if incremental_positive_ratio < 0.55:
            failed_rules.append("incremental_positive_ratio_below_55pct")
        if not incremental_statistically_positive:
            failed_rules.append("incremental_ic_not_positive_at_95pct")
        if positive_year_count < 2:
            failed_rules.append("incremental_ic_positive_in_fewer_than_two_years")
        diagnostic_factor_admission.append(
            {
                "factor": factor,
                "admitted_before_multiple_testing": pre_fdr_admitted,
                "admitted": False,
                "raw_signal": raw_signal,
                "incremental_signal": incremental_signal,
                "calibration_valid_periods": int(len(incremental_ic)),
                "raw_rank_ic_mean": raw_mean,
                "incremental_rank_ic_mean": incremental_mean,
                "incremental_positive_rank_ic_ratio": incremental_positive_ratio,
                "incremental_bootstrap_lower_95": incremental_low,
                "incremental_bootstrap_upper_95": incremental_high,
                "incremental_newey_west_t": incremental_nw_t,
                "incremental_newey_west_lag": incremental_nw_lag,
                "incremental_two_sided_p_value": incremental_p_value,
                "incremental_positive_year_count": int(positive_year_count),
                "failed_rules": failed_rules,
            }
        )
    diagnostic_q_values = _benjamini_hochberg(diagnostic_p_values)
    for row in diagnostic_factor_admission:
        q_value = diagnostic_q_values[row["factor"]]
        fdr_passed = bool(q_value is not None and q_value <= 0.10)
        row["bh_fdr_q_value"] = q_value
        row["bh_fdr_10pct_passed"] = fdr_passed
        row["admitted"] = bool(
            row["admitted_before_multiple_testing"] and fdr_passed
        )
        if not fdr_passed:
            row["failed_rules"].append("bh_fdr_q_above_10pct")
    admitted_diagnostic_factors = [
        row["factor"] for row in diagnostic_factor_admission if row["admitted"]
    ]
    holdout_period_frame = period_frame[
        pd.to_datetime(period_frame["exit_date"]) > calibration_cutoff
    ].copy()
    holdout_summary: dict[str, dict] = {}
    for signal in (
        "base_alpha_score_20d",
        "alpha_score_20d",
        "walk_forward_alpha_score_20d",
    ):
        current = holdout_period_frame[
            holdout_period_frame["signal"] == signal
        ]
        current_ic = pd.to_numeric(current["rank_ic"], errors="coerce")
        current_spread = pd.to_numeric(
            current["top_bottom_return"], errors="coerce"
        )
        holdout_summary[signal] = {
            "formation_period_count": int(len(current)),
            "rank_ic_mean": (
                float(current_ic.mean()) if current_ic.notna().any() else None
            ),
            "positive_rank_ic_ratio": (
                float((current_ic > 0).mean()) if len(current_ic) else None
            ),
            "top_bottom_return_mean": (
                float(current_spread.mean())
                if current_spread.notna().any()
                else None
            ),
        }
    formal_signal = "walk_forward_alpha_score_20d"
    formal_summary = signal_summary[formal_signal]
    formal_years = [
        row
        for row in year_summary
        if row["signal"] == formal_signal
    ]
    formal_sectors = [
        row
        for row in sector_summary
        if row["signal"] == formal_signal
    ]
    positive_year_count = sum(
        row["rank_ic_mean"] > 0 for row in formal_years
    )
    positive_sector_count = sum(
        row["rank_ic_mean"] > 0 for row in formal_sectors
    )
    holdout_ic = holdout_summary[formal_signal]["rank_ic_mean"]
    investment_evidence_passed = bool(
        formal_summary["statistically_positive_95"]
        and positive_year_count >= 2
        and positive_sector_count >= math.ceil(len(formal_sectors) / 2)
        and holdout_ic is not None
        and holdout_ic > 0
    )
    investment_evidence_status = (
        "passed"
        if investment_evidence_passed
        else (
            "exploratory"
            if formal_summary["rank_ic_mean"] > 0
            else "insufficient"
        )
    )

    payload = {
        "status": "completed",
        "factor_version": "pit_sector_20d_v4",
        "purpose": (
            "offline historical evidence only; no future label enters "
            "formation-date factor scores"
        ),
        "price_rule": (
            "evaluation_first_day_actual_open_to_"
            "evaluation_last_day_regular_close"
        ),
        "configuration": {
            "min_history_days": min_history_days,
            "horizon_days": horizon_days,
            "formation_step_days": formation_step_days,
            "quantiles": quantiles,
            "bootstrap_samples": bootstrap_samples,
            "random_seed": random_seed,
            "formation_frequency": (
                f"every {formation_step_days} benchmark market trading days; "
                "a suspended/untradable stock is excluded individually and "
                "does not remove the whole formation period"
            ),
            "market_calendar_source": calendar_source,
            "evaluation_window_rule": (
                "next exactly horizon_days benchmark trading dates; "
                "missing stock entry/exit prices invalidate only that stock label"
            ),
        },
        "formation_date_start": formation_dates[0].date().isoformat(),
        "formation_date_end": formation_dates[-1].date().isoformat(),
        "formation_period_count": len(formation_dates),
        "approximate_nonoverlapping_period_equivalent": float(
            len(formation_dates)
            * formation_step_days
            / horizon_days
        ),
        "observation_count": int(len(observation_frame)),
        "valid_label_count": int(observation_frame["valid_label"].sum()),
        "eligible_observation_count": int(
            (
                observation_frame["eligible_flag"].fillna(False)
                & observation_frame["valid_label"]
            ).sum()
        ),
        "signal_summary": signal_summary,
        "diagnostic_admission_rule": {
            "purpose": (
                "admit a short-horizon factor only when its sector-scored "
                "residual adds information beyond the base Alpha"
            ),
            "calibration_cutoff": calibration_cutoff.date().isoformat(),
            "calibration_rule": (
                "only labels whose exit_date is no later than the formation "
                "date immediately before the final 20-market-day holdout"
            ),
            "calibration_period_count": calibration_period_count,
            "minimum_valid_periods": minimum_admission_periods,
            "raw_rank_ic_mean_positive": True,
            "incremental_rank_ic_mean_positive": True,
            "incremental_positive_rank_ic_ratio_min": 0.55,
            "incremental_bootstrap_lower_95_above_zero": True,
            "incremental_positive_years_min": 2,
            "multiple_testing_method": "Benjamini-Hochberg FDR",
            "bh_fdr_q_value_max": 0.10,
        },
        "diagnostic_factor_admission": diagnostic_factor_admission,
        "admitted_diagnostic_factors": admitted_diagnostic_factors,
        "configured_diagnostic_factors": sorted(
            ALPHA_20D_DIAGNOSTIC_WEIGHTS
        ),
        "configured_admission_match": (
            set(admitted_diagnostic_factors)
            == set(ALPHA_20D_DIAGNOSTIC_WEIGHTS)
        ),
        "nested_walk_forward": {
            "signal": formal_signal,
            "rule": (
                "each formation date admits diagnostics only from labels whose "
                "exit date is earlier than that formation date; BH-FDR q<=10%"
            ),
            "minimum_prior_periods": 48,
            "diagnostic_weight_each": 0.10,
            "maximum_diagnostics": 2,
            "admission_audit": walk_forward_admission_audit,
        },
        "independent_final_holdout": {
            "cutoff": calibration_cutoff.date().isoformat(),
            "rule": (
                "periods whose labels end after the calibration cutoff; "
                "reported separately and not used by the full-sample gate"
            ),
            "signal_summary": holdout_summary,
        },
        "validation_status": {
            "engineering_validation_scope": (
                "produced separately by factor_validation_new.json"
            ),
            "investment_evidence_status": investment_evidence_status,
            "investment_evidence_passed": investment_evidence_passed,
            "formal_signal": formal_signal,
            "overall_statistically_positive_95": bool(
                formal_summary["statistically_positive_95"]
            ),
            "positive_year_count": int(positive_year_count),
            "positive_sector_count": int(positive_sector_count),
            "sector_count": int(len(formal_sectors)),
            "independent_holdout_rank_ic_mean": holdout_ic,
            "diagnostic_family_fdr_passed": bool(
                len(admitted_diagnostic_factors) > 0
            ),
            "interpretation": (
                "engineering pass does not imply predictive evidence pass"
            ),
        },
        "year_summary": year_summary,
        "sector_summary": sector_summary,
        "period_metrics": period_metrics,
    }
    _write_json(output / "rolling_alpha_validation.json", payload)
    return payload


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the factor engine's reproducible offline validation."
    )
    parser.add_argument(
        "--rolling-alpha-validation",
        action="store_true",
        help="Rebuild frequent 20-day Alpha and diagnostic-factor evidence.",
    )
    parser.add_argument("--factor-data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--benchmark-code", default="000300")
    parser.add_argument(
        "--formation-step-days",
        type=int,
        default=5,
        help="Market-trading-day step between rolling formation dates.",
    )
    parser.add_argument(
        "--benchmark-fallback",
        choices=["error", "pool_loo"],
        default="error",
    )
    args = parser.parse_args()
    if not args.rolling_alpha_validation:
        parser.error("--rolling-alpha-validation is required")
    result = run_rolling_alpha_validation(
        args.factor_data_dir.resolve(),
        args.output.resolve(),
        benchmark_code=args.benchmark_code,
        benchmark_fallback=args.benchmark_fallback,
        formation_step_days=args.formation_step_days,
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "factor_version": result["factor_version"],
                "formation_period_count": result["formation_period_count"],
                "observation_count": result["observation_count"],
                "core_signal_summary": {
                    signal: result["signal_summary"][signal]
                    for signal in (
                        "composite_score",
                        "base_alpha_score_20d",
                        "alpha_score_20d",
                    )
                },
                "admitted_diagnostic_factors": result[
                    "admitted_diagnostic_factors"
                ],
                "artifact": "rolling_alpha_validation.json",
            },
            ensure_ascii=False,
            indent=2,
        )
    )


__all__ = [
    "DEFAULT_FIELD_MAP",
    "DEFAULT_SECTOR_MAP",
    "DIAGNOSTIC_FACTORS_20D",
    "FactorConfig",
    "build_effective_dates",
    "build_pit_snapshot",
    "compute_analyst_factors",
    "compute_benchmark_context",
    "compute_common_factors",
    "compute_event_factors",
    "compute_fundamentals",
    "load_and_validate_sources",
    "load_benchmark_returns",
    "load_workflow_price_data",
    "run_factor_skill",
    "run_rolling_alpha_validation",
    "score_by_sector",
    "validate_and_write",
]


if __name__ == "__main__":
    _main()
