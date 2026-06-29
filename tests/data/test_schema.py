"""D1: 标准 schema 与抽象 provider 接口测试。"""
from datetime import datetime

import pandas as pd
import pytest

from data.schema import (
    REQUIRED_DAILY_COLUMNS,
    ADJUST_QFQ,
    empty_daily,
    validate_daily,
)
from data.providers.base import MarketDataProvider


def _good_daily() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
        "code": ["000001", "000001"],
        "open": [7.89, 7.72],
        "high": [7.91, 7.75],
        "low": [7.74, 7.69],
        "close": [7.74, 7.73],
        "volume": [1.15e8, 7.3e7],
        "amount": [1.07e9, 6.7e8],
        "turnover": [0.006, 0.004],
        "source": ["sina", "sina"],
        "adjust": [ADJUST_QFQ, ADJUST_QFQ],
        "fetched_at": pd.to_datetime([datetime.now(), datetime.now()]),
    })


class TestSchema:
    def test_empty_daily_has_all_columns(self):
        df = empty_daily()
        for col in REQUIRED_DAILY_COLUMNS:
            assert col in df.columns

    def test_valid_frame_passes(self):
        assert validate_daily(_good_daily()) == []

    def test_missing_required_column_detected(self):
        df = _good_daily().drop(columns=["close"])
        issues = validate_daily(df)
        assert any("close" in s for s in issues)

    def test_unknown_column_detected(self):
        df = _good_daily()
        df["涨跌幅"] = 1.0
        issues = validate_daily(df)
        assert any("未知列" in s for s in issues)

    def test_wrong_dtype_detected(self):
        df = _good_daily()
        df["close"] = df["close"].astype(str)
        issues = validate_daily(df)
        assert any("close" in s for s in issues)

    def test_bad_adjust_detected(self):
        df = _good_daily()
        df["adjust"] = "weird"
        issues = validate_daily(df)
        assert any("adjust" in s for s in issues)


class TestProviderInterface:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            MarketDataProvider()  # 抽象类不可实例化

    def test_concrete_subclass_returns_schema(self):
        class DummyProvider(MarketDataProvider):
            @property
            def name(self):
                return "dummy"

            def get_stock_list(self):
                return pd.DataFrame({"code": ["000001"], "name": ["平安银行"]})

            def get_trade_calendar(self):
                return pd.DataFrame({"date": pd.to_datetime(["2024-01-02"])})

            def get_daily(self, code, start_date, end_date, adjust=ADJUST_QFQ):
                return _good_daily()

        p = DummyProvider()
        assert p.name == "dummy"
        assert validate_daily(p.get_daily("000001", "20240101", "20240103")) == []
        assert list(p.get_stock_list().columns) == ["code", "name"]
