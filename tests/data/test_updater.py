"""D6-2: data/updater.py 测试（日线增量编排、质检报告、快照、失败续跑）。"""
from __future__ import annotations

import json
import logging

import numpy as np
import pandas as pd

from data.providers.base import ProviderError
from data.schema import empty_daily
from data.store import ParquetStore
from data.updater import run_update


def _settings(max_fail_ratio=0.5, min_history_days=2):
    return {
        "data": {"source": "mock", "adjust": "qfq"},
        "paths": {
            "raw_daily": "raw/daily",
            "concept_rankings": "raw/concepts/rankings",
            "quality": "quality",
            "snapshot": "snapshot/data_snapshot.json",
        },
        "update": {
            "full_history_start": "20240101",
            "refetch_window_days": 2,
            "max_fail_ratio": max_fail_ratio,
        },
        "quality": {"max_daily_change": 0.5, "min_history_days": min_history_days},
    }


def _daily(
    code: str,
    start: str,
    end: str,
    *,
    close=10.0,
    bad=False,
    source="mock",
    adjust="qfq",
    fetched_at="2024-02-01",
) -> pd.DataFrame:
    dates = pd.date_range(start, end, freq="D")
    base = np.linspace(close, close + len(dates) - 1, len(dates))
    df = pd.DataFrame(
        {
            "date": dates,
            "code": code,
            "open": base,
            "high": base + 0.1,
            "low": base - 0.1,
            "close": base,
            "volume": np.full(len(dates), 1000.0),
            "amount": np.full(len(dates), 10000.0),
            "turnover": np.nan,
            "source": source,
            "adjust": adjust,
            "fetched_at": pd.Timestamp(fetched_at),
        }
    )
    if bad and len(df):
        df.loc[0, "high"] = 1.0
        df.loc[0, "low"] = 9.0
    return df


def _series(code: str, start: str, end: str, *, close=100.0, fetched_at="2024-02-01") -> pd.DataFrame:
    """日期一致、收盘为常数的序列（便于按比值判断重锚）。"""
    dates = pd.date_range(start, end, freq="D")
    val = np.full(len(dates), float(close))
    return pd.DataFrame(
        {
            "date": dates,
            "code": code,
            "open": val,
            "high": val + 0.1,
            "low": val - 0.1,
            "close": val,
            "volume": np.full(len(dates), 1000.0),
            "amount": np.full(len(dates), 10000.0),
            "turnover": np.nan,
            "source": "mock",
            "adjust": "qfq",
            "fetched_at": pd.Timestamp(fetched_at),
        }
    )


class AnchorProvider:
    """按日期切片返回固定序列的 provider（用于校验锚漂移/无重叠等触发）。"""

    name = "mock"

    def __init__(self, code, series):
        self.code = code
        self.series = series
        self.calls = []

    def get_stock_list(self):
        return pd.DataFrame({"code": [self.code], "name": ["测试"]})

    def get_trade_calendar(self):
        return pd.DataFrame({"date": pd.date_range("2024-01-01", "2024-01-10", freq="D")})

    def get_daily(self, code, start_date, end_date, adjust="qfq"):
        self.calls.append({"code": code, "start_date": start_date, "end_date": end_date})
        s = pd.to_datetime(start_date)
        e = pd.to_datetime(end_date)
        df = self.series[(self.series["date"] >= s) & (self.series["date"] <= e)].copy()
        return df


class MockProvider:
    name = "mock"

    def __init__(self, codes, *, daily_by_code=None, errors=None, empty_codes=None):
        self.codes = codes
        self.daily_by_code = daily_by_code or {}
        self.errors = errors or {}
        self.empty_codes = set(empty_codes or [])
        self.calls = []

    def get_stock_list(self):
        return pd.DataFrame(
            {
                "code": [code for code, _ in self.codes],
                "name": [name for _, name in self.codes],
            }
        )

    def get_trade_calendar(self):
        return pd.DataFrame({"date": pd.date_range("2024-01-01", "2024-01-10", freq="D")})

    def get_daily(self, code, start_date, end_date, adjust="qfq"):
        self.calls.append(
            {"code": code, "start_date": start_date, "end_date": end_date, "adjust": adjust}
        )
        if code in self.errors:
            err = self.errors[code]
            raise err if isinstance(err, Exception) else RuntimeError(err)
        if code in self.empty_codes:
            return empty_daily()
        data = self.daily_by_code.get(code)
        if data is not None:
            return data.copy()
        return _daily(code, pd.to_datetime(start_date).strftime("%Y-%m-%d"), pd.to_datetime(end_date).strftime("%Y-%m-%d"))


class MockConceptProvider:
    name = "mock"

    def __init__(self, *, ranking=None, error=None):
        self._ranking = ranking
        self._error = error
        self.calls = []

    def get_concept_ranking(self, trade_date, top_n=None):
        self.calls.append(trade_date)
        if self._error is not None:
            raise self._error
        if self._ranking is not None:
            return self._ranking.copy()
        return pd.DataFrame(
            {
                "date": [pd.Timestamp(pd.to_datetime(trade_date))] * 2,
                "concept_code": ["8.TI", "9.TI"],
                "concept_name": ["AI", "芯片"],
                "pct_change": [5.0, 4.0],
                "rank": [1, 2],
            }
        )


def test_first_update_fetches_from_full_history_start_and_writes_reports(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider([("000001", "平安银行"), ("600000", "浦发银行")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-05")

    assert result["status"] == "ok"
    assert result["summary"]["stored"] == 2
    assert result["summary"]["failed"] == 0
    assert provider.calls == [
        {"code": "000001", "start_date": "20240101", "end_date": "20240105", "adjust": "qfq"},
        {"code": "600000", "start_date": "20240101", "end_date": "20240105", "adjust": "qfq"},
    ]
    assert len(store.read_daily("000001")) == 5
    assert (tmp_path / "quality" / "quality_report.json").exists()
    assert (tmp_path / "quality" / "quality_report.html").exists()
    assert store.read_snapshot()["summary"]["stored"] == 2


def test_update_logs_progress_to_stderr_logger(tmp_path, caplog):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider(
        [
            ("000001", "平安银行"),
            ("000002", "万科A"),
            ("000004", "国华网安"),
        ]
    )

    with caplog.at_level(logging.INFO, logger="data.updater"):
        result = run_update(settings, quote_provider=provider, store=store, today="2024-01-05")

    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert result["summary"]["stored"] == 3
    assert "开始更新日线：total=3" in messages
    assert "更新进度 1/3 code=000001" in messages
    assert "更新完成：stored=3 failed=0 empty=0" in messages


def test_existing_data_refetches_recent_trading_window_and_overwrites(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_daily("000001", "2024-01-01", "2024-01-05", close=10.0))
    refreshed = _daily("000001", "2024-01-03", "2024-01-08", close=99.0)
    provider = MockProvider([("000001", "平安银行")], daily_by_code={"000001": refreshed})

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert result["status"] == "ok"
    assert provider.calls[0]["start_date"] == "20240103"
    out = store.read_daily("000001")
    assert len(out) == 8
    jan3 = out[out["date"] == pd.Timestamp("2024-01-03")].iloc[0]
    assert jan3["close"] == 99.0


def test_single_stock_failure_continues_and_suggests_source_change_when_ratio_high(tmp_path):
    settings = _settings(max_fail_ratio=0.2)
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider(
        [("000001", "平安银行"), ("000002", "万科A"), ("600000", "浦发银行")],
        errors={"000002": "network down"},
    )

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-03")

    assert result["status"] == "partial"
    assert result["summary"]["stored"] == 2
    assert result["summary"]["failed"] == 1
    assert result["summary"]["suggest_change_source"]
    assert result["failures"][0]["code"] == "000002"
    assert not store.daily_path("000002").exists()


def test_blocked_stock_is_not_stored_but_reported(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider(
        [("600000", "浦发银行")],
        daily_by_code={"600000": _daily("600000", "2024-01-01", "2024-01-03", bad=True)},
    )

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-03")

    assert result["status"] == "ok"
    assert result["summary"]["blocked"] == 1
    assert result["summary"]["stored"] == 0
    assert not store.daily_path("600000").exists()
    report = json.loads((tmp_path / "quality" / "quality_report.json").read_text(encoding="utf-8"))
    assert "600000" in report["summary"]["block_codes"]


def test_skipped_stock_is_still_stored(tmp_path):
    settings = _settings(min_history_days=5)
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider([("300750", "宁德时代")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-02")

    assert result["status"] == "ok"
    assert result["summary"]["skipped"] == 1
    assert result["summary"]["stored"] == 1
    assert store.daily_path("300750").exists()


def test_empty_fetch_is_not_a_failure(tmp_path):
    settings = _settings(max_fail_ratio=0.2)
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider(
        [("000001", "平安银行"), ("600519", "贵州茅台")],
        empty_codes={"600519"},
    )

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-03")

    # 空返回属数据状态，不算取数失败，也不污染换源判断
    assert result["status"] == "ok"
    assert result["summary"]["failed"] == 0
    assert result["summary"]["empty"] == 1
    assert not result["summary"]["suggest_change_source"]
    assert "600519" in result["empty_codes"]
    assert not store.daily_path("600519").exists()
    assert store.daily_path("000001").exists()


def test_fetch_error_preserves_original_exception_type(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider(
        [("000001", "平安银行")],
        errors={"000001": ProviderError("rate limited")},
    )

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-03")

    assert result["status"] == "partial"
    assert result["failures"][0]["error_type"] == "ProviderError"


def test_concept_ranking_snapshot_written_for_end_date(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider([("000001", "平安银行")])
    concept = MockConceptProvider()

    result = run_update(
        settings, quote_provider=provider, concept_provider=concept, store=store, today="2024-01-05"
    )

    assert concept.calls == ["20240105"]
    assert result["concept"]["saved"]
    assert result["concept"]["rows"] == 2
    saved = store.read_concept_ranking("2024-01-05")
    assert saved["concept_name"].tolist() == ["AI", "芯片"]


def test_concept_failure_does_not_break_daily_update(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    provider = MockProvider([("000001", "平安银行")])
    concept = MockConceptProvider(error=ProviderError("ths_daily down"))

    result = run_update(
        settings, quote_provider=provider, concept_provider=concept, store=store, today="2024-01-05"
    )

    # 概念失败不影响日线更新主流程
    assert result["status"] == "ok"
    assert result["summary"]["stored"] == 1
    assert not result["concept"]["saved"]
    assert "ths_daily down" in result["concept"]["error"]


# ---- 整段重拉触发（换源 / 改口径 / qfq 锚漂移 / 无重叠）----

def test_source_change_triggers_full_refetch_and_replace(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    # 库内是 sina 源；当前 provider 是 mock -> 必须整段重拉
    store.write_daily(_daily("000001", "2024-01-01", "2024-01-05", source="sina"))
    provider = MockProvider([("000001", "平安银行")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert provider.calls[0]["start_date"] == "20240101"  # 从全量起点重拉
    assert result["refetch"] == [{"code": "000001", "reason": "source_changed"}]
    out = store.read_daily("000001")
    assert out["source"].iloc[-1] == "mock"  # 旧源行已被替换


def test_mixed_source_triggers_full_refetch_even_if_last_row_matches(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    old = pd.concat(
        [
            _daily("000001", "2024-01-01", "2024-01-02", source="sina"),
            _daily("000001", "2024-01-03", "2024-01-05", source="mock"),
        ],
        ignore_index=True,
    )
    store.write_daily(old)
    provider = MockProvider([("000001", "平安银行")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert provider.calls[0]["start_date"] == "20240101"
    assert result["refetch"] == [{"code": "000001", "reason": "source_changed"}]


def test_adjust_change_triggers_full_refetch(tmp_path):
    settings = _settings()  # 配置 adjust=qfq
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_daily("000001", "2024-01-01", "2024-01-05", adjust="hfq"))
    provider = MockProvider([("000001", "平安银行")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert provider.calls[0]["start_date"] == "20240101"
    assert result["refetch"] == [{"code": "000001", "reason": "adjust_changed"}]
    assert store.read_daily("000001")["adjust"].iloc[-1] == "qfq"


def test_mixed_adjust_triggers_full_refetch_even_if_last_row_matches(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    old = pd.concat(
        [
            _daily("000001", "2024-01-01", "2024-01-02", adjust="hfq"),
            _daily("000001", "2024-01-03", "2024-01-05", adjust="qfq"),
        ],
        ignore_index=True,
    )
    store.write_daily(old)
    provider = MockProvider([("000001", "平安银行")])

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert provider.calls[0]["start_date"] == "20240101"
    assert result["refetch"] == [{"code": "000001", "reason": "adjust_changed"}]


def test_anchor_drift_triggers_full_refetch_and_reanchors(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    # 旧锚收盘 100；新锚整体 ×0.8（除权重锚）-> 重叠日比值恒为 0.8
    store.write_daily(_series("000001", "2024-01-01", "2024-01-05", close=100.0, fetched_at="2024-01-06"))
    new_series = _series("000001", "2024-01-01", "2024-01-10", close=80.0, fetched_at="2024-02-10")
    provider = AnchorProvider("000001", new_series)

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-10")

    assert result["refetch"] == [{"code": "000001", "reason": "anchor_drift"}]
    starts = [c["start_date"] for c in provider.calls]
    assert "20240103" in starts  # 先按窗口拉
    assert "20240101" in starts  # 触发后从全量起点重拉
    out = store.read_daily("000001")
    assert out["date"].min() == pd.Timestamp("2024-01-01")
    assert out["date"].max() == pd.Timestamp("2024-01-10")
    assert (out["close"] == 80.0).all()  # 全段重锚为新锚


def test_uniform_no_dividend_keeps_incremental_window(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    series = _series("000001", "2024-01-01", "2024-01-10", close=100.0)
    store.write_daily(series[series["date"] <= pd.Timestamp("2024-01-05")])
    provider = AnchorProvider("000001", series)  # 重叠日比值=1，无漂移

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-10")

    assert result["refetch"] == []
    assert [c["start_date"] for c in provider.calls] == ["20240103"]  # 只拉窗口，不全量
    assert len(store.read_daily("000001")) == 10


def test_single_overlap_day_is_unverified_not_anchor_drift(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_series("000001", "2024-01-01", "2024-01-09", close=100.0))
    sparse = _series("000001", "2024-01-09", "2024-01-10", close=80.0, fetched_at="2024-02-10")
    provider = AnchorProvider("000001", sparse)

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-10")

    assert [c["start_date"] for c in provider.calls] == ["20240107"]
    assert result["refetch"] == []
    assert "000001" in result["unverified_codes"]


def test_no_overlap_is_flagged_unverified_without_data_loss(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_series("000001", "2024-01-01", "2024-01-05", close=100.0))
    # provider 只有 01-07 以后的数据，窗口与库内无重叠
    later = _series("000001", "2024-01-07", "2024-01-10", close=80.0, fetched_at="2024-02-10")
    provider = AnchorProvider("000001", later)

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-10")

    assert result["refetch"] == []
    assert "000001" in result["unverified_codes"]
    out = store.read_daily("000001")
    # 无重叠时保守：保留旧数据并合并，不整段替换、不丢历史
    assert out["date"].min() == pd.Timestamp("2024-01-01")
    assert pd.Timestamp("2024-01-07") in set(out["date"])


def test_partial_full_refetch_does_not_replace_existing_history(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_daily("000001", "2024-01-01", "2024-01-05", source="sina"))
    # 换源触发全量，但 provider 只返回 01-03 之后的数据，不能用它整文件替换旧历史。
    partial = _daily("000001", "2024-01-03", "2024-01-08", source="mock")
    provider = MockProvider([("000001", "平安银行")], daily_by_code={"000001": partial})

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-08")

    assert result["status"] == "partial"
    assert result["summary"]["stored"] == 0
    assert result["failures"][0]["code"] == "000001"
    assert "不完整" in result["failures"][0]["error"]
    out = store.read_daily("000001")
    assert out["date"].min() == pd.Timestamp("2024-01-01")
    assert out["source"].iloc[-1] == "sina"


def test_full_refetch_missing_interior_day_does_not_replace(tmp_path):
    settings = _settings()
    store = ParquetStore.from_settings(settings, root=tmp_path)
    store.write_daily(_daily("000001", "2024-01-01", "2024-01-05", source="sina"))
    # 端点一致(01-01~01-05)，但缺了旧有的内部交易日 01-03，不能整段替换丢历史。
    interior_gap = pd.concat(
        [
            _daily("000001", "2024-01-01", "2024-01-02", source="mock"),
            _daily("000001", "2024-01-04", "2024-01-05", source="mock"),
        ],
        ignore_index=True,
    )
    provider = MockProvider([("000001", "平安银行")], daily_by_code={"000001": interior_gap})

    result = run_update(settings, quote_provider=provider, store=store, today="2024-01-05")

    assert result["status"] == "partial"
    assert result["summary"]["stored"] == 0
    assert result["failures"][0]["code"] == "000001"
    out = store.read_daily("000001")
    assert pd.Timestamp("2024-01-03") in set(out["date"])  # 旧内部交易日仍在
    assert out["source"].iloc[-1] == "sina"
