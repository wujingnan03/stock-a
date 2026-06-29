"""TushareConceptProvider 测试：概念列表/排名/成分股（mock pro，无网络）。"""
import pandas as pd
import pytest

from data.providers.base import ProviderError
from data.providers.concept_provider import (
    CONCEPT_LIST_COLUMNS,
    CONCEPT_MEMBER_COLUMNS,
    CONCEPT_RANKING_COLUMNS,
    TushareConceptProvider,
)

# 每日概念涨跌幅（含一个非概念指数 999999.TI，应被过滤）
_DAILY = {
    "20240103": [("885810.TI", 5.0), ("885936.TI", 3.0), ("884233.TI", 1.0), ("999999.TI", 9.0)],
    "20240104": [("885810.TI", 4.0), ("885936.TI", 2.0), ("884233.TI", 6.0), ("999999.TI", 8.0)],
    "20240105": [("885810.TI", 7.0), ("885936.TI", 1.0), ("884233.TI", 2.0), ("999999.TI", 8.0)],
}


class FakePro:
    def ths_index(self, exchange="A", type="N"):
        return pd.DataFrame({
            "ts_code": ["885810.TI", "885936.TI", "884233.TI"],
            "name": ["概念A", "概念B", "概念C"],
            "count": [10.0, 20.0, 30.0],
            "exchange": ["A", "A", "A"],
            "list_date": ["20200101"] * 3,
            "type": ["N", "N", "N"],
        })

    def ths_daily(self, trade_date):
        rows = _DAILY[trade_date]
        return pd.DataFrame({
            "ts_code": [r[0] for r in rows],
            "trade_date": [trade_date] * len(rows),
            "pct_change": [r[1] for r in rows],
            "close": [100.0] * len(rows),
        })

    def ths_member(self, ts_code):
        return pd.DataFrame({
            "ts_code": [ts_code, ts_code],
            "con_code": ["000001.SZ", "600000.SH"],
            "con_name": ["平安银行", "浦发银行"],
        })


def make_provider():
    return TushareConceptProvider({"data": {"request_sleep": 0, "max_retries": 2}}, pro=FakePro())


def test_name():
    assert make_provider().name == "tushare"


def test_concept_list():
    df = make_provider().get_concept_list()
    assert list(df.columns) == CONCEPT_LIST_COLUMNS
    assert df["concept_code"].tolist() == ["885810.TI", "885936.TI", "884233.TI"]
    assert df["concept_name"].tolist() == ["概念A", "概念B", "概念C"]


def test_ranking_filters_sorts_and_ranks():
    df = make_provider().get_concept_ranking("20240105")
    assert list(df.columns) == CONCEPT_RANKING_COLUMNS
    # 999999.TI 非概念，应被过滤；只剩 3 个概念
    assert len(df) == 3
    assert df["concept_code"].tolist() == ["885810.TI", "884233.TI", "885936.TI"]
    assert df["rank"].tolist() == [1, 2, 3]
    assert df.iloc[0]["concept_name"] == "概念A"
    assert df.iloc[0]["date"] == pd.Timestamp("2024-01-05")


def test_ranking_top_n():
    df = make_provider().get_concept_ranking("20240105", top_n=2)
    assert len(df) == 2
    assert df["concept_code"].tolist() == ["885810.TI", "884233.TI"]


@pytest.mark.parametrize("top_n", [0, -1, "bad"])
def test_ranking_top_n_invalid(top_n):
    with pytest.raises(ProviderError):
        make_provider().get_concept_ranking("20240105", top_n=top_n)


def test_concept_list_cached_for_rankings():
    class CountingPro(FakePro):
        def __init__(self):
            self.index_calls = 0

        def ths_index(self, exchange="A", type="N"):
            self.index_calls += 1
            return super().ths_index(exchange=exchange, type=type)

    pro = CountingPro()
    prov = TushareConceptProvider({"data": {"request_sleep": 0}}, pro=pro)
    prov.get_concept_ranking("20240103", top_n=2)
    prov.get_concept_ranking("20240104", top_n=2)
    # 同一 provider 实例内只请求一次概念列表，降低限频风险
    assert pro.index_calls == 1


def test_concept_list_returns_copy_of_cache():
    prov = make_provider()
    first = prov.get_concept_list()
    first.loc[0, "concept_name"] = "被外部修改"
    second = prov.get_concept_list()
    assert second.loc[0, "concept_name"] == "概念A"


def test_ranking_empty():
    class EmptyPro(FakePro):
        def ths_daily(self, trade_date):
            return pd.DataFrame()
    prov = TushareConceptProvider({"data": {"request_sleep": 0}}, pro=EmptyPro())
    df = prov.get_concept_ranking("20240105")
    assert len(df) == 0
    assert list(df.columns) == CONCEPT_RANKING_COLUMNS


def test_members_normalizes_code():
    df = make_provider().get_concept_members("885810.TI")
    assert list(df.columns) == CONCEPT_MEMBER_COLUMNS
    assert df["code"].tolist() == ["000001", "600000"]
    assert df["concept_code"].tolist() == ["885810.TI", "885810.TI"]


def test_members_empty_code_raises():
    with pytest.raises(ProviderError):
        make_provider().get_concept_members("")


def test_continuous_top5_over_three_days():
    """验收：能判断某概念是否连续三个交易日进入 Top5。"""
    prov = make_provider()
    dates = ["20240103", "20240104", "20240105"]
    top5_sets = [
        set(prov.get_concept_ranking(d, top_n=5)["concept_code"]) for d in dates
    ]
    # 885810.TI 三天都在 Top5
    assert all("885810.TI" in s for s in top5_sets)
