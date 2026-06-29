"""AkshareProvider 测试：sina / 腾讯 字段映射与单位（mock akshare，无网络）。"""
import types

import pandas as pd
import pytest

from data.providers.akshare_provider import AkshareProvider
from data.providers.base import ProviderError
from data.schema import validate_daily


def _sina_daily(symbol, start_date, end_date, adjust):
    return pd.DataFrame({
        "date": ["2024-01-05", "2024-01-04"],  # 乱序
        "open": [10.0, 9.8],
        "high": [10.5, 10.0],
        "low": [9.7, 9.5],
        "close": [10.2, 9.9],
        "volume": [100000.0, 200000.0],   # 股
        "amount": [1.02e6, 1.98e6],        # 元
        "outstanding_share": [1e9, 1e9],
        "turnover": [0.001, 0.002],        # 比例
    })


def _tencent_hist(symbol, start_date, end_date, adjust):
    return pd.DataFrame({
        "date": ["2024-01-05", "2024-01-04"],
        "open": [10.0, 9.8],
        "close": [10.2, 9.9],
        "high": [10.5, 10.0],
        "low": [9.7, 9.5],
        "amount": [1000.0, 2000.0],  # 腾讯此列实为成交量(手)
    })


def make_ak(**overrides):
    ns = types.SimpleNamespace(
        stock_zh_a_daily=_sina_daily,
        stock_zh_a_hist_tx=_tencent_hist,
        stock_info_a_code_name=lambda: pd.DataFrame({"code": ["000001"], "name": ["平安银行"]}),
        tool_trade_date_hist_sina=lambda: pd.DataFrame({"trade_date": ["2024-01-04", "2024-01-05"]}),
    )
    for k, v in overrides.items():
        setattr(ns, k, v)
    return ns


def _cfg():
    return {"data": {"request_sleep": 0, "max_retries": 2}}


def test_unsupported_source_raises():
    with pytest.raises(ProviderError):
        AkshareProvider(_cfg(), source="eastmoney", ak_module=make_ak())


def test_sina_name_and_schema():
    prov = AkshareProvider(_cfg(), source="sina", ak_module=make_ak())
    assert prov.name == "sina"
    df = prov.get_daily("sz000001", "20240101", "20240131")
    assert validate_daily(df) == []
    assert df["date"].tolist() == [pd.Timestamp("2024-01-04"), pd.Timestamp("2024-01-05")]
    row = df[df["date"] == pd.Timestamp("2024-01-04")].iloc[0]
    assert row["volume"] == 200000.0
    assert row["amount"] == 1.98e6
    assert row["turnover"] == 0.002
    assert row["code"] == "000001"
    assert row["source"] == "sina"


def test_tencent_volume_conversion_and_nulls():
    prov = AkshareProvider(_cfg(), source="tencent", ak_module=make_ak())
    assert prov.name == "tencent"
    df = prov.get_daily("000001", "20240101", "20240131")
    assert validate_daily(df) == []
    row = df[df["date"] == pd.Timestamp("2024-01-04")].iloc[0]
    # 手->股：2000*100
    assert row["volume"] == 2000.0 * 100
    # 腾讯无成交额/换手率
    assert pd.isna(row["amount"])
    assert pd.isna(row["turnover"])


def test_sina_passes_prefixed_symbol():
    captured = {}

    def spy(symbol, start_date, end_date, adjust):
        captured["symbol"] = symbol
        captured["adjust"] = adjust
        return _sina_daily(symbol, start_date, end_date, adjust)

    prov = AkshareProvider(_cfg(), source="sina", ak_module=make_ak(stock_zh_a_daily=spy))
    prov.get_daily("600000", "20240101", "20240131")
    assert captured["symbol"] == "sh600000"
    assert captured["adjust"] == "qfq"


def test_empty_returns_empty_schema():
    prov = AkshareProvider(_cfg(), source="sina",
                           ak_module=make_ak(stock_zh_a_daily=lambda **k: pd.DataFrame()))
    df = prov.get_daily("000001", "20240101", "20240131")
    assert len(df) == 0
    assert validate_daily(df) == []
