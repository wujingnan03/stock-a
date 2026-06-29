"""TushareProvider 测试：字段映射、单位换算（mock pro / pro_bar，无网络）。"""
import pandas as pd
import pytest

from data.providers.base import ProviderError
from data.providers.tushare_provider import TushareProvider
from data.schema import validate_daily


class FakePro:
    def stock_basic(self, exchange="", list_status="L", fields=""):
        return pd.DataFrame({
            "ts_code": ["000001.SZ", "600000.SH", "920819.BJ"],
            "name": ["平安银行", "浦发银行", "某北交所"],
        })

    def trade_cal(self, exchange="SSE", start_date="", end_date=""):
        return pd.DataFrame({
            "cal_date": ["20240101", "20240102", "20240103"],
            "is_open": [0, 1, 1],
        })


def fake_pro_bar(ts_code, adj, start_date, end_date, api=None):
    # 故意乱序，验证按 date 升序排序
    return pd.DataFrame({
        "ts_code": [ts_code, ts_code],
        "trade_date": ["20240105", "20240104"],
        "open": [10.0, 9.8],
        "high": [10.5, 10.0],
        "low": [9.7, 9.5],
        "close": [10.2, 9.9],
        "vol": [1000.0, 2000.0],      # 手
        "amount": [1234.0, 5678.0],   # 千元
    })


def make_provider():
    return TushareProvider({"data": {"request_sleep": 0, "max_retries": 2}},
                           pro=FakePro(), pro_bar=fake_pro_bar)


def test_name():
    assert make_provider().name == "tushare"


def test_get_stock_list_normalizes_code():
    df = make_provider().get_stock_list()
    assert list(df.columns) == ["code", "name"]
    assert df["code"].tolist() == ["000001", "600000", "920819"]


def test_get_trade_calendar_only_open_days():
    df = make_provider().get_trade_calendar("20240101", "20240103")
    assert len(df) == 2
    assert df["date"].tolist() == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]


def test_get_daily_schema_and_units():
    df = make_provider().get_daily("sz000001", "20240101", "20240131")
    assert validate_daily(df) == []
    # 升序
    assert df["date"].tolist() == [pd.Timestamp("2024-01-04"), pd.Timestamp("2024-01-05")]
    # 手->股：2000*100；千元->元：5678*1000（对应 20240104 那行）
    row = df[df["date"] == pd.Timestamp("2024-01-04")].iloc[0]
    assert row["volume"] == 2000.0 * 100
    assert row["amount"] == 5678.0 * 1000
    assert row["code"] == "000001"
    assert row["source"] == "tushare"
    assert row["adjust"] == "qfq"


def test_get_daily_empty_returns_empty_schema():
    prov = TushareProvider({"data": {"request_sleep": 0}}, pro=FakePro(),
                           pro_bar=lambda **k: pd.DataFrame())
    df = prov.get_daily("000001", "20240101", "20240131")
    assert len(df) == 0
    assert validate_daily(df) == []


def test_invalid_adjust_raises():
    with pytest.raises(ProviderError):
        make_provider().get_daily("000001", "20240101", "20240131", adjust="bad")


def test_passes_ts_code_to_pro_bar():
    captured = {}

    def spy(ts_code, adj, start_date, end_date, api=None):
        captured["ts_code"] = ts_code
        captured["adj"] = adj
        captured["api"] = api
        return fake_pro_bar(ts_code, adj, start_date, end_date)

    fake_pro = FakePro()
    prov = TushareProvider({"data": {"request_sleep": 0}}, pro=fake_pro, pro_bar=spy)
    prov.get_daily("600000", "20240101", "20240131")
    assert captured["ts_code"] == "600000.SH"
    assert captured["adj"] == "qfq"
    # pro_bar 必须复用绑定 token 的 pro 实例（否则会 api init error）
    assert captured["api"] is fake_pro
