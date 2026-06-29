"""D4: 日线清洗测试（轻量校验：去重/排序/schema 兜齐）。"""
import pandas as pd
import pytest

from data.cleaner import clean_daily, CleaningError
from data.schema import ALL_DAILY_COLUMNS, validate_daily


def _row(code, date, close, fetched_at="2024-02-01", **kw):
    base = {
        "date": date, "code": code,
        "open": close, "high": close, "low": close, "close": close,
        "volume": 1000.0, "amount": 1000.0, "turnover": 0.01,
        "source": "tushare", "adjust": "qfq", "fetched_at": fetched_at,
    }
    base.update(kw)
    return base


def test_empty_returns_schema():
    df = clean_daily(pd.DataFrame())
    assert len(df) == 0
    assert list(df.columns) == ALL_DAILY_COLUMNS
    assert validate_daily(df) == []


def test_sorts_by_date():
    raw = pd.DataFrame([
        _row("000001", "2024-01-05", 10.5),
        _row("000001", "2024-01-03", 10.1),
        _row("000001", "2024-01-04", 10.3),
    ])
    out = clean_daily(raw)
    assert out["date"].tolist() == [
        pd.Timestamp("2024-01-03"), pd.Timestamp("2024-01-04"), pd.Timestamp("2024-01-05")
    ]
    assert validate_daily(out) == []


def test_dedup_keep_latest_by_fetched_at():
    raw = pd.DataFrame([
        _row("000001", "2024-01-03", 10.1, fetched_at="2024-02-01"),
        _row("000001", "2024-01-03", 99.9, fetched_at="2024-02-05"),  # 更新的抓取
    ])
    out = clean_daily(raw)
    assert len(out) == 1
    assert out.iloc[0]["close"] == 99.9


def test_dedup_keep_first():
    raw = pd.DataFrame([
        _row("000001", "2024-01-03", 10.1, fetched_at="2024-02-01"),
        _row("000001", "2024-01-03", 99.9, fetched_at="2024-02-05"),
    ])
    out = clean_daily(raw, dedup_keep="first")
    assert len(out) == 1
    assert out.iloc[0]["close"] == 10.1


def test_missing_optional_columns_filled():
    raw = pd.DataFrame([{
        "date": "2024-01-03", "code": "000001",
        "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 1000.0,
    }])
    out = clean_daily(raw)
    assert list(out.columns) == ALL_DAILY_COLUMNS
    assert validate_daily(out) == []
    assert pd.isna(out.iloc[0]["amount"])


def test_missing_required_column_raises():
    raw = pd.DataFrame([{"date": "2024-01-03", "code": "000001", "open": 10.0}])
    with pytest.raises(CleaningError):
        clean_daily(raw)


def test_type_coercion_from_strings():
    raw = pd.DataFrame([
        _row("000001", "2024-01-03", "10.1", volume="1000"),
    ])
    out = clean_daily(raw)
    assert out["close"].dtype == "float64"
    assert out["volume"].dtype == "float64"
    assert pd.api.types.is_datetime64_any_dtype(out["date"])
    assert validate_daily(out) == []


def test_drops_unknown_columns():
    raw = pd.DataFrame([_row("000001", "2024-01-03", 10.0, extra_col="x")])
    out = clean_daily(raw)
    assert "extra_col" not in out.columns
    assert validate_daily(out) == []


def test_multi_code_sorted_and_deduped():
    raw = pd.DataFrame([
        _row("600000", "2024-01-03", 7.0),
        _row("000001", "2024-01-04", 10.4),
        _row("000001", "2024-01-03", 10.1),
    ])
    out = clean_daily(raw)
    assert out["code"].tolist() == ["000001", "000001", "600000"]
    assert validate_daily(out) == []


def test_invalid_dedup_keep_raises():
    raw = pd.DataFrame([_row("000001", "2024-01-03", 10.0)])
    with pytest.raises(CleaningError):
        clean_daily(raw, dedup_keep="bad")
