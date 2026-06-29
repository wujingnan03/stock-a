from __future__ import annotations

import pandas as pd

from factors.trend import add_downtrend_factors


def _daily(code: str, closes: list[float], *, start: str = "2024-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(closes), freq="D")
    return pd.DataFrame({"date": dates, "code": code, "close": closes})


def test_downtrend_detected_with_drop_value():
    df = _daily("000001", [100.0, 90.0, 80.0, 70.0, 60.0])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    last = out.iloc[-1]
    assert last["downtrend_drop"] == 0.4  # (100-60)/100
    assert bool(last["is_downtrend"])


def test_sideways_is_not_downtrend():
    df = _daily("000001", [100.0, 101.0, 99.0, 100.0, 100.5])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    assert not bool(out.iloc[-1]["is_downtrend"])


def test_uptrend_is_not_downtrend():
    df = _daily("000001", [60.0, 70.0, 80.0, 90.0, 100.0])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    last = out.iloc[-1]
    assert last["downtrend_drop"] == 0.0
    assert not bool(last["is_downtrend"])


def test_insufficient_history_has_no_signal():
    df = _daily("000001", [100.0, 90.0, 80.0, 70.0])  # 4 行 < lookback 5

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    assert out["downtrend_drop"].isna().all()
    assert not out["is_downtrend"].any()


def test_min_drop_threshold_respected():
    # 跌幅 10% < 阈值 15% -> 不算下跌趋势
    df = _daily("000001", [100.0, 97.0, 95.0, 92.0, 90.0])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    last = out.iloc[-1]
    assert round(float(last["downtrend_drop"]), 4) == 0.10
    assert not bool(last["is_downtrend"])


def test_midwindow_spike_not_counted_as_downtrend():
    # 先冲高后回落：首尾仅跌 10% (<15%)，不应因中途冲高被误判为下跌。
    # 口径=首尾跌幅 (window起点->当前收盘)，排除“涨完回吐”的假阳性。
    df = _daily("000001", [100.0, 130.0, 90.0])

    out = add_downtrend_factors(df, lookback=3, min_drop=0.15)

    last = out.iloc[-1]
    assert round(float(last["downtrend_drop"]), 4) == 0.10  # (100-90)/100
    assert not bool(last["is_downtrend"])


def test_net_up_has_zero_drop_and_not_downtrend():
    # 净上涨：跌幅口径不为负，钉为 0，且非下跌趋势。
    df = _daily("000001", [100.0, 130.0, 110.0, 95.0, 105.0])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    last = out.iloc[-1]
    assert float(last["downtrend_drop"]) == 0.0
    assert not bool(last["is_downtrend"])


def test_drop_exactly_at_threshold_is_downtrend():
    # 跌幅恰为 15% 且净下跌 -> True（>= 边界）。
    df = _daily("000001", [100.0, 95.0, 92.0, 88.0, 85.0])

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    last = out.iloc[-1]
    assert round(float(last["downtrend_drop"]), 4) == 0.15
    assert bool(last["is_downtrend"])


def test_empty_input_returns_factor_columns_without_error():
    empty = pd.DataFrame({"date": [], "code": [], "close": []})

    out = add_downtrend_factors(empty, lookback=5, min_drop=0.15)

    assert len(out) == 0
    for col in ("downtrend_drop", "is_downtrend"):
        assert col in out.columns


def test_single_series_without_code_column():
    df = pd.DataFrame(
        {"date": pd.date_range("2024-01-01", periods=5, freq="D"), "close": [100.0, 90.0, 80.0, 70.0, 60.0]}
    )

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15)

    assert bool(out.iloc[-1]["is_downtrend"])


def test_custom_price_column_and_missing_column_raises():
    df = _daily("000001", [100.0, 90.0, 80.0, 70.0, 60.0]).rename(columns={"close": "adj_close"})

    out = add_downtrend_factors(df, lookback=5, min_drop=0.15, price_col="adj_close")
    assert bool(out.iloc[-1]["is_downtrend"])

    try:
        add_downtrend_factors(df, lookback=5, min_drop=0.15)  # 默认 close 缺失
    except ValueError:
        pass
    else:
        raise AssertionError("缺价列应报错")


def test_groups_by_code_and_sorts_by_date():
    down = _daily("000001", [100.0, 90.0, 80.0, 70.0, 60.0])
    flat = _daily("000002", [100.0, 100.0, 100.0, 100.0, 100.0])
    raw = pd.concat([down, flat], ignore_index=True).sort_values("date", ascending=False)

    out = add_downtrend_factors(raw, lookback=5, min_drop=0.15)

    by_code = out.groupby("code")["is_downtrend"].sum()
    assert int(by_code["000001"]) == 1
    assert int(by_code["000002"]) == 0


def test_invalid_params_raise():
    df = _daily("000001", [100.0] * 5)
    for bad in (
        dict(lookback=1, min_drop=0.1),
        dict(lookback=5, min_drop=0.0),
        dict(lookback=5, min_drop=1.0),
    ):
        try:
            add_downtrend_factors(df, **bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"非法参数应报错: {bad}")
