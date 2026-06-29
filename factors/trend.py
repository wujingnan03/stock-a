"""F2: 箱体前下跌趋势因子。

判断每个交易日往前看 `lookback` 个交易日的窗口，是否构成“箱体前下跌”：
- 口径=首尾跌幅：`downtrend_drop = (窗口起点收盘 - 当前收盘) / 窗口起点收盘`。
- 净上涨时跌幅钉为 0（不为负）；`downtrend_drop >= min_drop` 即视为整体下行到位。
  采用首尾跌幅而非峰值回撤，避免“中途冲高再回吐”被误判为下跌趋势。

只产出因子列，不做选股判定（组合留给策略层）。窗口/阈值由调用方按
config 的 `strategy.box_breakout.downtrend_lookback / downtrend_min_drop` 传入。
"""
from __future__ import annotations

import pandas as pd


def _group_key(out: pd.DataFrame):
    return out["code"] if "code" in out.columns else pd.Series("_", index=out.index)


def add_downtrend_factors(
    df: pd.DataFrame,
    lookback: int = 60,
    min_drop: float = 0.15,
    price_col: str = "close",
) -> pd.DataFrame:
    """添加下跌趋势因子列。

    输出列：
    - `downtrend_drop`：窗口起点到当前收盘的首尾跌幅（净上涨钉为 0），窗口不足时为 NaN。
    - `is_downtrend`：首尾跌幅 ≥ `min_drop`（已隐含净下跌）。
    """
    if int(lookback) < 2:
        raise ValueError(f"lookback 必须 ≥ 2: {lookback}")
    if not (0.0 < float(min_drop) < 1.0):
        raise ValueError(f"min_drop 必须在 (0, 1) 区间: {min_drop}")
    if price_col not in df.columns:
        raise ValueError(f"缺少价格列: {price_col}")

    lookback = int(lookback)
    min_drop = float(min_drop)

    sort_cols = ["date"] if "code" not in df.columns else ["code", "date"]
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out[price_col] = pd.to_numeric(out[price_col], errors="coerce")
    out = out.sort_values(sort_cols).reset_index(drop=True)

    groups = _group_key(out)
    grouped = out.groupby(groups, sort=False)[price_col]
    # 窗口起点收盘：含当日共 lookback 根，故起点为 shift(lookback-1)。
    window_first = grouped.shift(lookback - 1)

    drop = (window_first - out[price_col]) / window_first
    out["downtrend_drop"] = drop.clip(lower=0.0)  # 净上涨钉为 0；窗口不足处保持 NaN
    out["is_downtrend"] = out["downtrend_drop"] >= min_drop
    return out
