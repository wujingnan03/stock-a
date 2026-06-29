from __future__ import annotations

import pandas as pd

from factors.box import detect_box_breakout

# 测试统一用小参数，便于构造短序列；生产由 config 注入 30/60。
PARAMS = dict(
    swing_k=1,
    neckline_tolerance=0.03,
    min_touches=2,
    box_min_days=8,
    box_max_days=12,
    breakout_buffer=0.0,
)


def _df(code: str, bars: list[tuple[float, float, float]], *, start: str = "2024-01-01") -> pd.DataFrame:
    """bars = [(high, low, close), ...]，open 用 close 占位。"""
    dates = pd.date_range(start, periods=len(bars), freq="D")
    highs = [b[0] for b in bars]
    lows = [b[1] for b in bars]
    closes = [b[2] for b in bars]
    return pd.DataFrame(
        {
            "date": dates,
            "code": code,
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
        }
    )


def _zigzag_box(n: int, *, top: float = 11.0, bottom: float = 10.0) -> list[tuple[float, float, float]]:
    """构造在 [bottom, top] 之间来回震荡的箱体：偶数根触顶、奇数根触底。"""
    bars: list[tuple[float, float, float]] = []
    for i in range(n):
        if i % 2 == 0:
            bars.append((top, top - 0.5, top - 0.1))  # 触顶根
        else:
            bars.append((bottom + 0.5, bottom, bottom + 0.1))  # 触底根
    return bars


def test_detects_box_and_close_breakout():
    bars = _zigzag_box(12)
    bars.append((11.6, 11.3, 11.5))  # 突破根：收盘 11.5 > 上颈线 11.0
    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert out.has_box
    assert out.breakout
    assert out.passed
    assert out.reason == "ok"
    assert out.upper_touches >= 2
    assert out.lower_touches >= 2
    assert abs(out.upper - 11.0) < 0.05
    assert abs(out.lower - 10.0) < 0.05
    assert PARAMS["box_min_days"] <= out.box_days <= PARAMS["box_max_days"]


def test_intraday_breakout_without_close_is_not_breakout():
    bars = _zigzag_box(12)
    bars.append((11.6, 10.9, 10.95))  # 盘中冲到 11.6，但收盘 10.95 未破 11.0
    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert out.has_box
    assert not out.breakout
    assert not out.passed
    assert out.reason == "no_breakout"


def test_prefers_recent_breakout_box_over_older_unbroken_box():
    bars: list[tuple[float, float, float]] = []
    # 较早的长箱体上沿在 12，最后收盘 11.5 未突破它。
    for i in range(12):
        if i % 2 == 0:
            bars.append((12.0, 11.5, 11.9))
        else:
            bars.append((10.5, 10.0, 10.1))
    # 最近的短箱体上沿在 11，最后收盘 11.5 已突破它。
    for i in range(8):
        if i % 2 == 0:
            bars.append((11.0, 10.5, 10.9))
        else:
            bars.append((10.5, 10.0, 10.1))
    bars.append((11.6, 11.2, 11.5))

    out = detect_box_breakout(_df("000001", bars), **{**PARAMS, "box_max_days": 20})

    assert out.passed
    assert out.breakout
    assert out.box_days == 8
    assert abs(out.upper - 11.0) < 0.05


def test_trending_is_not_a_box():
    bars = [(10.0 + i * 0.5, 9.5 + i * 0.5, 9.8 + i * 0.5) for i in range(13)]
    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert not out.has_box
    assert not out.passed
    assert out.reason == "no_valid_box"


def test_neckline_uses_multi_touch_cluster_not_raw_max():
    """孤立尖峰（插针）不应被当作上颈线；颈线取触点最密的价位簇。"""
    bars: list[tuple[float, float, float]] = []
    for i in range(12):
        if i % 2 == 0:
            high, low, close = 10.5, 10.2, 10.4  # 触顶簇在 10.5
        else:
            high, low, close = 10.3, 10.0, 10.1  # 触底簇在 10.0
        if i == 4:
            high = 11.0  # 孤立尖峰（插针），收盘仍在区间内
        bars.append((high, low, close))
    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert out.has_box
    assert abs(out.upper - 10.5) < 0.05  # 颈线是 10.5 簇，不是原始最高 11.0
    assert out.upper_touches >= 2


def test_adjacent_flat_top_counts_as_one_touch():
    bars = [
        (10.6, 10.3, 10.4),
        (11.0, 10.6, 10.9),
        (11.0, 10.6, 10.9),  # 连续平台，只应算一次触顶
        (10.6, 10.3, 10.4),
        (10.6, 10.0, 10.1),
        (10.6, 10.3, 10.4),
        (10.6, 10.3, 10.4),
        (10.6, 10.3, 10.4),
        (10.6, 10.0, 10.1),
        (10.6, 10.3, 10.4),
        (10.6, 10.3, 10.4),
        (10.6, 10.3, 10.4),
        (11.5, 11.2, 11.4),
    ]

    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert not out.has_box
    assert out.reason == "no_valid_box"


def test_insufficient_history():
    bars = _zigzag_box(6)  # 不足 box_min_days + 1 根
    out = detect_box_breakout(_df("000001", bars), **PARAMS)

    assert not out.has_box
    assert out.reason == "insufficient_history"


def test_too_narrow_box_is_filtered():
    # 上下颈线仅 1% 间距，窄于 min_box_height_pct=0.03。
    bars: list[tuple[float, float, float]] = []
    for i in range(12):
        if i % 2 == 0:
            bars.append((10.10, 10.05, 10.08))
        else:
            bars.append((10.05, 10.00, 10.02))
    bars.append((10.30, 10.20, 10.25))  # 即便最后收盘更高，也不该有有效箱体
    out = detect_box_breakout(
        _df("000001", bars), **{**PARAMS, "min_box_height_pct": 0.03, "max_box_height_pct": 0.30}
    )

    assert not out.has_box
    assert out.reason == "no_valid_box"


def test_too_wide_box_is_filtered():
    # 上下颈线 50% 间距，宽于 max_box_height_pct=0.30。
    bars: list[tuple[float, float, float]] = []
    for i in range(12):
        if i % 2 == 0:
            bars.append((15.0, 14.0, 14.5))
        else:
            bars.append((11.0, 10.0, 10.5))
    bars.append((15.5, 15.1, 15.3))
    out = detect_box_breakout(
        _df("000001", bars), **{**PARAMS, "min_box_height_pct": 0.03, "max_box_height_pct": 0.30}
    )

    assert not out.has_box
    assert out.reason == "no_valid_box"


def test_normal_width_box_passes_with_filter():
    # 上下颈线 10% 间距，落在 [0.03, 0.30]，应正常识别。
    bars = _zigzag_box(12)
    bars.append((11.6, 11.3, 11.5))
    out = detect_box_breakout(
        _df("000001", bars), **{**PARAMS, "min_box_height_pct": 0.03, "max_box_height_pct": 0.30}
    )

    assert out.has_box
    assert out.passed


def test_multiple_codes_raise():
    a = _df("000001", _zigzag_box(12))
    b = _df("000002", _zigzag_box(12), start="2024-03-01")
    df = pd.concat([a, b], ignore_index=True)

    try:
        detect_box_breakout(df, **PARAMS)
    except ValueError as exc:
        assert "单只股票" in str(exc)
    else:
        raise AssertionError("多 code 输入应抛出 ValueError")


def test_invalid_params_raise():
    df = _df("000001", _zigzag_box(12))
    for bad in (
        dict(neckline_tolerance=0.0),
        dict(neckline_tolerance=1.0),
        dict(inside_ratio=0.0),
        dict(inside_ratio=1.5),
        dict(min_touches=1),
        dict(box_min_days=20, box_max_days=10),
    ):
        params = {**PARAMS, **bad}
        try:
            detect_box_breakout(df, **params)
        except ValueError:
            pass
        else:
            raise AssertionError(f"非法参数应抛出 ValueError: {bad}")


def test_invalid_date_or_price_raises():
    df = _df("000001", _zigzag_box(12))
    df["date"] = df["date"].astype("object")
    df.loc[0, "date"] = "bad-date"
    try:
        detect_box_breakout(df, **PARAMS)
    except ValueError as exc:
        assert "无效 date" in str(exc)
    else:
        raise AssertionError("无效 date 应抛出 ValueError")

    df = _df("000001", _zigzag_box(12))
    df.loc[0, "close"] = None
    try:
        detect_box_breakout(df, **PARAMS)
    except ValueError as exc:
        assert "无效价格" in str(exc)
    else:
        raise AssertionError("无效价格应抛出 ValueError")
