from __future__ import annotations

import pandas as pd

from factors.ma import add_moving_average_factors


def _daily(code: str, closes: list[float], *, start: str = "2024-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(closes), freq="D")
    return pd.DataFrame({"date": dates, "code": code, "close": closes})


def test_adds_ma_columns_and_detects_cross_only_on_cross_day():
    df = _daily("000001", [10.0] * 20 + [30.0, 30.0])

    out = add_moving_average_factors(df)

    cross_day = out[out["date"] == pd.Timestamp("2024-01-21")].iloc[0]
    assert cross_day["ma5"] == 14.0
    assert cross_day["ma10"] == 12.0
    assert cross_day["ma20"] == 11.0
    assert bool(cross_day["ma5_cross_ma10"])
    assert bool(cross_day["ma10_cross_ma20"])
    assert bool(cross_day["ma_bullish"])
    assert bool(cross_day["ma_golden_cross"])

    next_day = out[out["date"] == pd.Timestamp("2024-01-22")].iloc[0]
    assert bool(next_day["ma_bullish"])
    assert not bool(next_day["ma_golden_cross"])


def test_insufficient_history_has_no_valid_cross():
    df = _daily("000001", [10.0] * 19)

    out = add_moving_average_factors(df)

    assert out["ma20"].isna().all()
    assert not out["ma_golden_cross"].any()


def test_accepts_positional_windows_and_custom_price_column():
    df = _daily("000001", [10.0] * 4 + [30.0]).rename(columns={"close": "adj_close"})

    out = add_moving_average_factors(df, (2, 3, 4), "adj_close")

    assert {"ma2", "ma3", "ma4"}.issubset(out.columns)
    assert bool(out.iloc[-1]["ma_golden_cross"])


def test_golden_cross_triggers_when_only_mid_long_crosses():
    # V 形：上行段 ma2 先上穿 ma3，随后 ma3 才上穿 ma5。
    # 手算在 i=8 当天：ma2>ma3>ma5(多头)，ma3_cross_ma5=True 而 ma2_cross_ma3=False。
    closes = [20, 18, 16, 14, 12, 10, 12, 14, 16, 18, 20, 22, 24]
    df = _daily("000001", [float(c) for c in closes])

    out = add_moving_average_factors(df, (2, 3, 5))
    only_mid_long = out[
        out["ma3_cross_ma5"] & ~out["ma2_cross_ma3"] & out["ma_bullish"]
    ]

    assert len(only_mid_long) >= 1
    assert bool(only_mid_long.iloc[0]["ma_golden_cross"])


def test_empty_input_returns_factor_columns_without_error():
    empty = pd.DataFrame({"date": [], "code": [], "close": []})

    out = add_moving_average_factors(empty)

    assert len(out) == 0
    for col in ("ma5", "ma10", "ma20", "ma_bullish", "ma_golden_cross"):
        assert col in out.columns


def test_unordered_windows_raise():
    df = _daily("000001", [10.0] * 21)

    try:
        add_moving_average_factors(df, (20, 10, 5))
    except ValueError:
        pass
    else:
        raise AssertionError("windows 非升序应报错")


def test_sorts_by_date_and_groups_by_code():
    a = _daily("000001", [10.0] * 20 + [30.0])
    b = _daily("000002", [10.0] * 21)
    raw = pd.concat([a, b], ignore_index=True).sort_values("date", ascending=False)

    out = add_moving_average_factors(raw)

    assert out.groupby("code")["date"].first().to_dict() == {
        "000001": pd.Timestamp("2024-01-01"),
        "000002": pd.Timestamp("2024-01-01"),
    }
    assert int(out.groupby("code")["ma_golden_cross"].sum()["000001"]) == 1
    assert int(out.groupby("code")["ma_golden_cross"].sum()["000002"]) == 0
