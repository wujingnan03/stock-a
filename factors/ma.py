"""F1: 均线与金叉因子。"""
from __future__ import annotations

import pandas as pd


def _group_key(out: pd.DataFrame):
    return out["code"] if "code" in out.columns else pd.Series("_", index=out.index)


def add_moving_average_factors(
    df: pd.DataFrame,
    windows: tuple[int, int, int] = (5, 10, 20),
    price_col: str = "close",
) -> pd.DataFrame:
    """添加 MA 与金叉因子列。

    输出列：
    - `ma{window}`：对应窗口简单移动平均，窗口不足时为 NaN。
    - `ma5_cross_ma10` / `ma10_cross_ma20`：仅上穿当天为 True。
    - `ma_bullish`：短中长期均线多头排列。
    - `ma_golden_cross`：上穿当天且已形成多头排列。
    """
    if len(windows) != 3:
        raise ValueError("windows 必须包含短/中/长三个窗口")
    short, mid, long = windows
    if not (short < mid < long):
        raise ValueError(f"windows 必须按短<中<长升序: {windows}")
    if price_col not in df.columns:
        raise ValueError(f"缺少价格列: {price_col}")

    sort_cols = ["date"] if "code" not in df.columns else ["code", "date"]
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out[price_col] = pd.to_numeric(out[price_col], errors="coerce")
    out = out.sort_values(sort_cols).reset_index(drop=True)

    groups = _group_key(out)
    grouped = out.groupby(groups, sort=False)[price_col]
    for window in windows:
        out[f"ma{window}"] = grouped.transform(
            lambda s, w=window: s.rolling(w, min_periods=w).mean()
        )

    short_col = f"ma{short}"
    mid_col = f"ma{mid}"
    long_col = f"ma{long}"
    prev_short = out.groupby(groups, sort=False)[short_col].shift(1)
    prev_mid = out.groupby(groups, sort=False)[mid_col].shift(1)
    prev_long = out.groupby(groups, sort=False)[long_col].shift(1)

    out[f"ma{short}_cross_ma{mid}"] = (out[short_col] > out[mid_col]) & (prev_short <= prev_mid)
    out[f"ma{mid}_cross_ma{long}"] = (out[mid_col] > out[long_col]) & (prev_mid <= prev_long)
    out["ma_bullish"] = (out[short_col] > out[mid_col]) & (out[mid_col] > out[long_col])
    out["ma_golden_cross"] = (
        out["ma_bullish"]
        & (out[f"ma{short}_cross_ma{mid}"] | out[f"ma{mid}_cross_ma{long}"])
    )
    return out
