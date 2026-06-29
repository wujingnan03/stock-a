"""D6-1: data/store.py 测试（幂等/合并/窗口覆盖/原子写/空表/概念榜/快照）。"""
from __future__ import annotations

import pandas as pd
import pytest

from data.schema import ALL_DAILY_COLUMNS, validate_daily
from data.store import ParquetStore, _atomic_write


@pytest.fixture()
def store(tmp_path):
    return ParquetStore(root=tmp_path)


def _row(code, date, close, fetched_at="2024-02-01", **kw):
    base = {
        "date": date, "code": code,
        "open": close, "high": close, "low": close, "close": close,
        "volume": 1000.0, "amount": 1000.0, "turnover": 0.01,
        "source": "tushare", "adjust": "qfq", "fetched_at": fetched_at,
    }
    base.update(kw)
    return base


def _daily(code, dates_closes, fetched_at="2024-02-01"):
    return pd.DataFrame([_row(code, d, c, fetched_at=fetched_at) for d, c in dates_closes])


# ---- 日线 ----

def test_read_missing_returns_empty_schema(store):
    df = store.read_daily("000001")
    assert len(df) == 0
    assert list(df.columns) == ALL_DAILY_COLUMNS


def test_write_then_read_roundtrip(store):
    raw = _daily("000001", [("2024-01-03", 10.1), ("2024-01-04", 10.3)])
    written = store.write_daily(raw)
    assert written == ["000001"]
    out = store.read_daily("000001")
    assert len(out) == 2
    assert validate_daily(out) == []
    assert out["close"].tolist() == [10.1, 10.3]


def test_idempotent_no_duplicate_rows(store):
    raw = _daily("000001", [("2024-01-03", 10.1), ("2024-01-04", 10.3)])
    store.write_daily(raw)
    store.write_daily(raw)  # 重复写同样数据
    out = store.read_daily("000001")
    assert len(out) == 2


def test_merge_appends_new_dates_sorted(store):
    store.write_daily(_daily("000001", [("2024-01-04", 10.3)]))
    store.write_daily(_daily("000001", [("2024-01-03", 10.1), ("2024-01-05", 10.5)]))
    out = store.read_daily("000001")
    assert out["date"].tolist() == [
        pd.Timestamp("2024-01-03"), pd.Timestamp("2024-01-04"), pd.Timestamp("2024-01-05")
    ]


def test_write_daily_replace_overwrites_whole_file(store):
    store.write_daily(_daily("000001", [("2024-01-01", 10.0), ("2024-01-02", 10.1)]))
    # 整段重拉（新锚），replace 应丢弃旧行、只留新数据
    store.write_daily(
        _daily("000001", [("2024-01-02", 8.0), ("2024-01-03", 8.1)], fetched_at="2024-03-01"),
        replace=True,
    )
    out = store.read_daily("000001")
    assert out["date"].tolist() == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
    assert out["close"].tolist() == [8.0, 8.1]


def test_window_overwrite_keeps_latest_fetch(store):
    store.write_daily(_daily("000001", [("2024-01-03", 10.1)], fetched_at="2024-02-01"))
    # 重拉同一天，价格被修正，且抓取时间更新 -> 应覆盖旧值
    store.write_daily(_daily("000001", [("2024-01-03", 88.8)], fetched_at="2024-02-10"))
    out = store.read_daily("000001")
    assert len(out) == 1
    assert out.iloc[0]["close"] == 88.8


def test_write_multi_code_separates_files(store):
    raw = pd.concat([
        _daily("000001", [("2024-01-03", 10.1)]),
        _daily("600000", [("2024-01-03", 7.0)]),
    ], ignore_index=True)
    written = store.write_daily(raw)
    assert sorted(written) == ["000001", "600000"]
    assert store.daily_path("000001").exists()
    assert store.daily_path("600000").exists()
    assert len(store.read_daily("000001")) == 1
    assert len(store.read_daily("600000")) == 1


def test_write_empty_does_nothing(store):
    assert store.write_daily(pd.DataFrame()) == []
    assert not store.daily_path("000001").exists()


def test_last_date(store):
    assert store.last_date("000001") is None
    store.write_daily(_daily("000001", [("2024-01-03", 10.1), ("2024-01-05", 10.5)]))
    assert store.last_date("000001") == pd.Timestamp("2024-01-05")


def test_atomic_write_leaves_no_tmp_file(store):
    store.write_daily(_daily("000001", [("2024-01-03", 10.1)]))
    leftovers = list(store.daily_dir.glob("*.tmp"))
    assert leftovers == []


# ---- 概念当日榜 ----

def _ranking(date, names):
    n = len(names)
    return pd.DataFrame({
        "date": [pd.Timestamp(date)] * n,
        "concept_code": [f"{i}.TI" for i in range(n)],
        "concept_name": names,
        "pct_change": [5.0 - i for i in range(n)],
        "rank": list(range(1, n + 1)),
    })


def test_concept_ranking_roundtrip(store):
    df = _ranking("2024-01-03", ["AI", "芯片", "新能源"])
    path = store.write_concept_ranking(df, "2024-01-03")
    assert path is not None and path.exists()
    out = store.read_concept_ranking("2024-01-03")
    assert out["concept_name"].tolist() == ["AI", "芯片", "新能源"]


def test_concept_ranking_drops_extra_columns_and_orders_schema(store):
    df = _ranking("2024-01-03", ["AI"])
    df["raw_extra"] = "provider-only"
    path = store.write_concept_ranking(df, "2024-01-03")
    assert path is not None and path.exists()
    out = store.read_concept_ranking("2024-01-03")
    assert list(out.columns) == ["date", "concept_code", "concept_name", "pct_change", "rank"]
    assert "raw_extra" not in out.columns


def test_concept_ranking_missing_required_column_raises(store):
    df = _ranking("2024-01-03", ["AI"]).drop(columns=["rank"])
    with pytest.raises(ValueError, match="概念榜缺少必填列"):
        store.write_concept_ranking(df, "2024-01-03")
    assert not store.concept_ranking_path("2024-01-03").exists()


def test_concept_ranking_idempotent_overwrite(store):
    store.write_concept_ranking(_ranking("2024-01-03", ["AI", "芯片"]), "2024-01-03")
    store.write_concept_ranking(_ranking("2024-01-03", ["新能源"]), "2024-01-03")
    out = store.read_concept_ranking("2024-01-03")
    assert len(out) == 1
    assert out.iloc[0]["concept_name"] == "新能源"


def test_concept_ranking_missing_returns_empty(store):
    out = store.read_concept_ranking("2024-01-03")
    assert len(out) == 0
    assert "concept_code" in out.columns


def test_concept_ranking_empty_not_written(store):
    assert store.write_concept_ranking(pd.DataFrame(), "2024-01-03") is None
    assert not store.concept_ranking_path("2024-01-03").exists()


def test_concept_date_key_formats_equivalent(store):
    store.write_concept_ranking(_ranking("2024-01-03", ["AI"]), "2024-01-03")
    # 不同写法应命中同一文件
    assert len(store.read_concept_ranking("20240103")) == 1
    assert len(store.read_concept_ranking(pd.Timestamp("2024-01-03"))) == 1


# ---- 快照 ----

def test_snapshot_roundtrip(store):
    assert store.read_snapshot() is None
    snap = {"source": "tushare", "rows": 123, "end": "2024-01-05"}
    store.write_snapshot(snap)
    assert store.read_snapshot() == snap


def test_atomic_write_failure_keeps_old_file_and_cleans_tmp(tmp_path):
    target = tmp_path / "snapshot.json"
    target.write_text("old", encoding="utf-8")

    def fail_after_tmp_write(tmp):
        tmp.write_text("new-partial", encoding="utf-8")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        _atomic_write(target, fail_after_tmp_write)

    assert target.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.glob("*.tmp")) == []


# ---- from_settings ----

def test_from_settings_uses_paths(tmp_path):
    settings = {"paths": {"raw_daily": "raw/d", "concept_rankings": "raw/c"}}
    st = ParquetStore.from_settings(settings, root=tmp_path)
    st.write_daily(_daily("000001", [("2024-01-03", 10.1)]))
    assert (tmp_path / "raw" / "d" / "000001.parquet").exists()
