from __future__ import annotations

import pandas as pd

from strategies.box_breakout import BoxBreakoutStrategy


SIGNAL_DATE = "2024-01-13"


def _settings() -> dict:
    return {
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
        }
    }


def _daily(code: str, closes: list[float]) -> pd.DataFrame:
    highs: list[float] = []
    lows: list[float] = []
    for close in closes:
        if close == 10.9:
            highs.append(11.0)
            lows.append(10.5)
        elif close == 10.1:
            highs.append(10.5)
            lows.append(10.0)
        elif close >= 11.5 and len(closes) >= 13:
            highs.append(close + 0.1)
            lows.append(close - 0.3)
        else:
            highs.append(close + 0.2)
            lows.append(close - 0.2)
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


def _box_candidate(code: str, *, breakout_close: float = 13.0) -> pd.DataFrame:
    # 先下跌，再形成 10~11 的横盘箱体，最后收盘突破。
    closes = [20.0, 18.0, 16.0, 14.0, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, breakout_close]
    return _daily(code, closes)


def _theme_rankings() -> pd.DataFrame:
    rows = []
    for date in pd.date_range("2024-01-11", periods=3, freq="D"):
        rows.append((date, "A", "热点A", 5.0, 1))
        rows.append((date, "B", "普通B", 1.0, 6))
    return pd.DataFrame(rows, columns=["date", "concept_code", "concept_name", "pct_change", "rank"])


def _theme_members() -> pd.DataFrame:
    return pd.DataFrame({"concept_code": ["A"], "code": ["000001"], "name": ["股000001"]})


def test_box_breakout_strategy_outputs_step_counts_and_reasons():
    strategy = BoxBreakoutStrategy(_settings())
    daily_by_code = {
        "000001": _box_candidate("000001"),  # 全部通过
        "000002": _daily("000002", [10.0, 10.1, 10.2]),  # 历史不足
        "000003": _daily("000003", [10.0, 10.2, 10.1, 10.3, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 13.0]),  # 无箱体前下跌
        "000004": _daily("000004", [20.0, 18.0, 16.0, 14.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0]),  # 非箱体
        "000005": _box_candidate("000005", breakout_close=11.5),  # 箱体突破但没有金叉
        "000006": _box_candidate("000006"),  # 非热点成分股
    }

    result = strategy.run(
        daily_by_code=daily_by_code,
        rankings=_theme_rankings(),
        members=_theme_members(),
        signal_date=SIGNAL_DATE,
        stock_names={code: f"股{code}" for code in daily_by_code},
    )
    payload = result.to_dict()

    assert [s["name"] for s in payload["steps"]] == [
        "history",
        "box_breakout",
        "downtrend",
        "ma_golden_cross",
        "theme",
    ]
    assert payload["steps"][0]["input_count"] == 6
    assert payload["steps"][0]["passed_count"] == 5
    assert payload["steps"][0]["failed_reasons"] == {"insufficient_history": 1}
    assert payload["steps"][1]["input_count"] == 5
    assert payload["steps"][1]["passed_count"] == 4
    assert payload["steps"][1]["failed_reasons"] == {"box_no_valid_box": 1}
    assert payload["steps"][2]["input_count"] == 4
    assert payload["steps"][2]["failed_reasons"] == {"downtrend_not_met": 1}
    assert payload["steps"][3]["input_count"] == 3
    assert payload["steps"][3]["failed_reasons"] == {"ma_golden_cross_not_met": 1}
    assert payload["steps"][4]["input_count"] == 2
    assert payload["steps"][4]["failed_reasons"] == {"not_hot_theme": 1}

    assert [row["code"] for row in payload["signals"]] == ["000001"]
    signal = payload["signals"][0]
    assert set(signal) == {
        "code",
        "name",
        "strategy",
        "signal_date",
        "score",
        "passed_steps",
        "failed_reason",
        "evidence",
        "chart_path",
    }
    assert signal["strategy"] == "box_breakout"
    assert signal["signal_date"] == SIGNAL_DATE
    assert signal["failed_reason"] is None
    assert signal["passed_steps"] == ["history", "box_breakout", "downtrend", "ma_golden_cross", "theme"]
    assert signal["evidence"]["box"]["upper"] == 11.0
    assert signal["evidence"]["theme_concepts"] == ["A"]

    rejected = {row["code"]: row["failed_reason"] for row in payload["rejected"]}
    assert rejected == {
        "000002": "insufficient_history",
        "000003": "downtrend_not_met",
        "000004": "box_no_valid_box",
        "000005": "ma_golden_cross_not_met",
        "000006": "not_hot_theme",
    }


def test_theme_history_gap_fails_at_theme_step():
    strategy = BoxBreakoutStrategy(_settings())

    result = strategy.run(
        daily_by_code={"000001": _box_candidate("000001")},
        rankings=pd.DataFrame(columns=["date", "concept_code", "concept_name", "pct_change", "rank"]),
        members=_theme_members(),
        signal_date=SIGNAL_DATE,
        stock_names={"000001": "股000001"},
    ).to_dict()

    assert result["signals"] == []
    assert result["steps"][-1]["failed_reasons"] == {"insufficient_theme_history": 1}
    assert result["rejected"][0]["failed_reason"] == "insufficient_theme_history"


def test_downtrend_window_insufficient_has_specific_reason():
    settings = _settings()
    settings["strategy"]["box_breakout"]["downtrend_lookback"] = 8
    strategy = BoxBreakoutStrategy(settings)

    result = strategy.run(
        daily_by_code={"000001": _box_candidate("000001")},
        rankings=_theme_rankings(),
        members=_theme_members(),
        signal_date=SIGNAL_DATE,
        stock_names={"000001": "股000001"},
    ).to_dict()

    assert result["signals"] == []
    assert result["steps"][2]["failed_reasons"] == {"insufficient_downtrend_history": 1}
    assert result["rejected"][0]["failed_reason"] == "insufficient_downtrend_history"


def test_missing_hot_concept_members_has_specific_reason():
    strategy = BoxBreakoutStrategy(_settings())

    result = strategy.run(
        daily_by_code={"000001": _box_candidate("000001")},
        rankings=_theme_rankings(),
        members=pd.DataFrame(columns=["concept_code", "code", "name"]),
        signal_date=SIGNAL_DATE,
        stock_names={"000001": "股000001"},
    ).to_dict()

    assert result["signals"] == []
    assert result["steps"][-1]["failed_reasons"] == {"theme_members_missing": 1}
    assert result["rejected"][0]["failed_reason"] == "theme_members_missing"


def test_unknown_or_empty_input_returns_empty_result():
    strategy = BoxBreakoutStrategy(_settings())

    result = strategy.run(
        daily_by_code={},
        rankings=_theme_rankings(),
        members=_theme_members(),
        signal_date=SIGNAL_DATE,
    ).to_dict()

    assert result["signals"] == []
    assert result["rejected"] == []
    assert result["steps"][0]["input_count"] == 0
