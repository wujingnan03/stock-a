"""data/quality.py 单元测试。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.quality import (
    LEVEL_BLOCK,
    LEVEL_SKIP,
    LEVEL_WARN,
    evaluate_daily,
)


def _make_daily(n: int = 100, code: str = "000001.SZ") -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=n)
    base = np.linspace(10.0, 12.0, n)
    return pd.DataFrame(
        {
            "date": dates,
            "code": code,
            "open": base,
            "high": base + 0.1,
            "low": base - 0.1,
            "close": base,
            "volume": np.full(n, 1_000_000.0),
            "amount": np.full(n, 1.0e7),
            "turnover": np.nan,
            "source": "tushare",
            "adjust": "qfq",
            "fetched_at": pd.Timestamp("2024-06-01"),
        }
    )


def _rules(result) -> set[str]:
    return {i.rule for i in result.issues}


def test_normal_passes():
    res = evaluate_daily(_make_daily())
    assert not res.blocked
    assert not res.skipped
    assert res.passed
    assert res.issues == []
    assert res.stats["rows"] == 100


def test_high_lt_low_blocks():
    df = _make_daily()
    df.loc[5, "high"] = 1.0
    df.loc[5, "low"] = 9.0
    res = evaluate_daily(df)
    assert res.blocked
    assert "HIGH_LT_LOW" in _rules(res)


def test_non_positive_price_blocks():
    df = _make_daily()
    df.loc[3, "close"] = 0.0
    res = evaluate_daily(df)
    assert res.blocked
    assert "NON_POSITIVE_PRICE" in _rules(res)


def test_nan_price_blocks():
    df = _make_daily()
    df.loc[3, "close"] = np.nan
    res = evaluate_daily(df)
    assert res.blocked
    assert "MISSING_PRICE" in _rules(res)


def test_open_or_close_outside_high_low_blocks():
    df = _make_daily()
    df.loc[3, "open"] = df.loc[3, "high"] + 1.0
    df.loc[4, "close"] = df.loc[4, "low"] - 1.0
    res = evaluate_daily(df)
    assert res.blocked
    assert "OHLC_OUT_OF_RANGE" in _rules(res)


def test_missing_required_column_blocks():
    df = _make_daily().drop(columns=["close"])
    res = evaluate_daily(df)
    assert res.blocked
    assert "MISSING_REQUIRED" in _rules(res)


def test_duplicate_date_blocks():
    df = _make_daily(10)
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
    res = evaluate_daily(df)
    assert res.blocked
    assert "DUPLICATE_DATE" in _rules(res)


def test_missing_adjust_blocks():
    df = _make_daily()
    df["adjust"] = pd.NA
    res = evaluate_daily(df)
    assert res.blocked
    assert "MISSING_ADJUST" in _rules(res)


def test_insufficient_history_skips():
    res = evaluate_daily(_make_daily(20))
    assert not res.blocked
    assert res.skipped
    assert "INSUFFICIENT_HISTORY" in _rules(res)
    assert {i.rule: i.level for i in res.issues}["INSUFFICIENT_HISTORY"] == LEVEL_SKIP


def test_unparseable_date_blocks_without_raising():
    df = _make_daily()
    df["date"] = df["date"].astype("object")
    df.loc[3, "date"] = "bad-date"
    res = evaluate_daily(df)
    assert res.blocked
    assert "DATE_UNPARSEABLE" in _rules(res)


def test_abnormal_change_warns():
    df = _make_daily()
    df.loc[50, "close"] = df.loc[49, "close"] * 2  # +100% 跳变
    df.loc[50, "high"] = df.loc[50, "close"] + 0.1
    df.loc[50, "low"] = df.loc[50, "close"] - 0.1
    df.loc[50, "open"] = df.loc[50, "close"]
    res = evaluate_daily(df)
    assert not res.blocked
    rules = _rules(res)
    assert "ABNORMAL_CHANGE" in rules


def test_zero_volume_warns():
    df = _make_daily()
    df.loc[10, "volume"] = 0.0
    res = evaluate_daily(df)
    assert not res.blocked
    assert "ZERO_VOLUME" in _rules(res)


def test_all_zero_volume_skips_as_suspended():
    df = _make_daily()
    df["volume"] = 0.0
    res = evaluate_daily(df)
    assert res.skipped
    assert "SUSPENDED" in _rules(res)


def test_missing_trading_days_warns_with_calendar():
    df = _make_daily(100)
    df = df.drop(index=[40, 41]).reset_index(drop=True)
    cal = pd.DataFrame({"date": pd.bdate_range("2024-01-01", periods=100)})
    res = evaluate_daily(df, trade_calendar=cal)
    assert "MISSING_TRADING_DAYS" in _rules(res)


def test_custom_threshold_via_cfg():
    df = _make_daily()
    df.loc[30, "close"] = df.loc[29, "close"] * 1.15  # +15%
    df.loc[30, "high"] = df.loc[30, "close"] + 0.1
    df.loc[30, "low"] = df.loc[30, "close"] - 0.1
    df.loc[30, "open"] = df.loc[30, "close"]
    # 默认 22% 不触发；阈值降到 10% 则触发
    assert "ABNORMAL_CHANGE" not in _rules(evaluate_daily(df))
    res = evaluate_daily(df, quality_cfg={"max_daily_change": 0.10})
    assert "ABNORMAL_CHANGE" in _rules(res)


def test_empty_blocks():
    df = _make_daily(0)
    res = evaluate_daily(df)
    assert res.blocked
    assert "EMPTY" in _rules(res)


def test_levels_are_distinct():
    df = _make_daily(20)  # 触发 warn+skip
    df.loc[5, "volume"] = 0.0  # warn
    res = evaluate_daily(df)
    levels = {i.level for i in res.issues}
    assert LEVEL_WARN in levels
    assert LEVEL_SKIP not in levels or res.skipped
    assert LEVEL_BLOCK not in levels
