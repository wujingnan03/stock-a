from __future__ import annotations

import json

import pandas as pd

from data.store import ParquetStore
from data.providers.base import ProviderError
from screener.pipeline import load_strategy, register_strategy, run_screen


SIGNAL_DATE = "2024-01-13"


class FakeConceptProvider:
    def get_concept_members(self, concept_code: str) -> pd.DataFrame:
        if concept_code == "A":
            return pd.DataFrame({"concept_code": ["A"], "code": ["000001"], "name": ["股000001"]})
        return pd.DataFrame(columns=["concept_code", "code", "name"])


class ExplodingConceptProvider:
    def get_concept_members(self, concept_code: str) -> pd.DataFrame:
        raise AssertionError("概念榜历史不足时不应请求成分股")


def _settings() -> dict:
    return {
        "paths": {
            "raw_daily": "raw/daily",
            "concept_rankings": "raw/concepts/rankings",
            "snapshot": "snapshot.json",
            "runs": "runs",
        },
        "strategy": {
            "box_breakout": {
                "ma_windows": [2, 3, 4],
                "cross_window": 1,
                "downtrend_lookback": 4,
                "downtrend_min_drop": 0.10,
                "swing_k": 1,
                "neckline_tolerance": 0.03,
                "min_touches": 2,
                "box_min_days": 6,
                "box_max_days": 8,
                "box_min_height_pct": 0.0,
                "box_max_height_pct": 1.0,
                "breakout_buffer": 0.0,
                "theme_top_n": 5,
                "theme_consecutive_days": 3,
            }
        },
    }


def _daily(code: str = "000001") -> pd.DataFrame:
    closes = [20.0, 18.0, 16.0, 14.0, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 13.0]
    highs = [c + 0.2 for c in closes]
    lows = [c - 0.2 for c in closes]
    for i, c in enumerate(closes):
        if c == 10.9:
            highs[i], lows[i] = 11.0, 10.5
        elif c == 10.1:
            highs[i], lows[i] = 10.5, 10.0
        elif c == 13.0:
            highs[i], lows[i] = 13.1, 12.7
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=len(closes), freq="D"),
            "code": code,
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": 1000,
        }
    )


def _ranking(date: str) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime([date, date]),
            "concept_code": ["A", "B"],
            "concept_name": ["热点A", "普通B"],
            "pct_change": [5.0, 1.0],
            "rank": [1, 6],
        }
    )


def test_run_screen_loads_local_data_and_writes_run_result(tmp_path):
    settings = _settings()
    store = ParquetStore(root=tmp_path, paths=settings["paths"])
    store.write_daily(_daily())
    for day in ("2024-01-11", "2024-01-12", "2024-01-13"):
        store.write_concept_ranking(_ranking(day), day)

    result = run_screen(
        settings,
        strategy_name="box_breakout",
        signal_date=SIGNAL_DATE,
        store=store,
        concept_provider=FakeConceptProvider(),
    )

    assert result["status"] == "ok"
    assert result["strategy"] == "box_breakout"
    assert result["signal_date"] == SIGNAL_DATE
    assert result["summary"]["input"] == 1
    assert result["summary"]["selected"] == 1
    assert result["signals"][0]["code"] == "000001"
    assert result["run_id"].startswith("box_breakout_20240113_")
    run_path = tmp_path / settings["paths"]["runs"] / f'{result["run_id"]}.json'
    assert run_path.exists()
    saved = json.loads(run_path.read_text(encoding="utf-8"))
    assert saved["run_id"] == result["run_id"]
    assert saved["signals"][0]["code"] == "000001"


def test_run_screen_unknown_strategy_raises(tmp_path):
    settings = _settings()
    store = ParquetStore(root=tmp_path, paths=settings["paths"])

    try:
        run_screen(settings, strategy_name="missing", signal_date=SIGNAL_DATE, store=store)
    except ValueError as exc:
        assert "未知策略" in str(exc)
    else:
        raise AssertionError("未知策略应抛出 ValueError")


def test_run_screen_without_daily_data_raises_data_unavailable(tmp_path):
    settings = _settings()
    store = ParquetStore(root=tmp_path, paths=settings["paths"])

    try:
        run_screen(settings, strategy_name="box_breakout", signal_date=SIGNAL_DATE, store=store)
    except ProviderError as exc:
        assert "无本地日线数据" in str(exc)
    else:
        raise AssertionError("无本地日线数据应抛出 ProviderError")


def test_run_screen_does_not_call_concept_provider_when_theme_history_insufficient(tmp_path):
    settings = _settings()
    store = ParquetStore(root=tmp_path, paths=settings["paths"])
    store.write_daily(_daily())
    for day in ("2024-01-12", "2024-01-13"):  # 仅两天，少于 theme_consecutive_days=3
        store.write_concept_ranking(_ranking(day), day)

    result = run_screen(
        settings,
        strategy_name="box_breakout",
        signal_date=SIGNAL_DATE,
        store=store,
        concept_provider=ExplodingConceptProvider(),
    )

    assert result["status"] == "ok"
    assert result["signals"] == []
    assert result["steps"][-1]["failed_reasons"] == {"insufficient_theme_history": 1}


def test_strategy_registry_allows_external_strategy_without_editing_box_breakout():
    class DummyStrategy:
        name = "dummy"

    register_strategy("dummy", lambda settings: DummyStrategy())

    loaded = load_strategy("dummy", settings={})

    assert loaded.name == "dummy"
