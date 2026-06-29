"""F3: 箱体、颈线与收盘突破因子。

对单只股票的日线序列，在“最后一根=突破候选日”上识别其前方的横盘箱体并判断收盘突破：

1. 摆动高低点：`high[i]` 是左右各 `swing_k` 根内的局部极大值即为摆动高点，低点同理。
2. 同水平聚类：把价格相近（容差 `neckline_tolerance`）的摆动高点聚成上颈线、低点聚成下颈线；
   取“触点最密的价位簇”，孤立尖峰（插针）不会被当作颈线。
3. 有效箱体：上/下颈线触点均 ≥ `min_touches`、上颈线 > 下颈线、箱体高度
   `(upper-lower)/lower` 落在 `[min_box_height_pct, max_box_height_pct]`、且窗口内多数收盘在区间内。
4. 箱体周期：在 `[box_min_days, box_max_days]` 内，从长到短取最近一个有效箱体（最近完成优先）。
5. 收盘突破：突破根收盘价 > 上颈线 ×(1 + `breakout_buffer`)。

只产出单只股票的结构化结果，不做多因子组合（留给策略层）。参数由调用方按 config 的
`strategy.box_breakout.*` 传入。
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class BoxBreakoutResult:
    passed: bool  # has_box and breakout
    has_box: bool
    breakout: bool
    upper: float | None
    lower: float | None
    upper_touches: int
    lower_touches: int
    box_days: int
    reason: str  # ok | no_breakout | no_valid_box | insufficient_history


def _swing_indices(values: list[float], k: int, kind: str) -> list[int]:
    """返回摆动高/低点的下标；边缘 k 根因无完整邻域而排除。"""
    n = len(values)
    candidates: list[int] = []
    for i in range(k, n - k):
        window = values[i - k : i + k + 1]
        v = values[i]
        if kind == "high" and v == max(window) and v > min(window):
            candidates.append(i)
        elif kind == "low" and v == min(window) and v < max(window):
            candidates.append(i)

    # 连续同价平台只算一次触碰，避免两个相邻高点/低点虚增触点数。
    out: list[int] = []
    run: list[int] = []
    for idx in candidates:
        if run and idx == run[-1] + 1 and values[idx] == values[run[-1]]:
            run.append(idx)
            continue
        if run:
            out.append(run[len(run) // 2])
        run = [idx]
    if run:
        out.append(run[len(run) // 2])
    return out


def _cluster_level(prices: list[float], tol: float, prefer: str) -> tuple[float | None, int]:
    """取触点最密的价位簇；平票时上颈线偏高、下颈线偏低。返回 (颈线价, 触点数)。"""
    if not prices:
        return (None, 0)
    best_key: tuple[int, float] | None = None
    best_level: float | None = None
    best_count = 0
    for center in prices:
        band = [p for p in prices if abs(p - center) <= tol * center]
        count = len(band)
        level = sum(band) / count
        key = (count, level if prefer == "high" else -level)
        if best_key is None or key > best_key:
            best_key = key
            best_level = level
            best_count = count
    return (best_level, best_count)


def _evaluate_box(
    window: pd.DataFrame,
    *,
    swing_k: int,
    tol: float,
    min_touches: int,
    inside_ratio: float,
    min_height_pct: float,
    max_height_pct: float,
    high_col: str,
    low_col: str,
    close_col: str,
) -> tuple[bool, float | None, float | None, int, int]:
    highs = window[high_col].tolist()
    lows = window[low_col].tolist()
    closes = window[close_col].tolist()

    swing_high_prices = [highs[i] for i in _swing_indices(highs, swing_k, "high")]
    swing_low_prices = [lows[i] for i in _swing_indices(lows, swing_k, "low")]

    upper, upper_touches = _cluster_level(swing_high_prices, tol, prefer="high")
    lower, lower_touches = _cluster_level(swing_low_prices, tol, prefer="low")

    if upper is None or lower is None or upper <= lower:
        return (False, upper, lower, upper_touches, lower_touches)
    if upper_touches < min_touches or lower_touches < min_touches:
        return (False, upper, lower, upper_touches, lower_touches)

    # 箱体高度过滤：过窄≈贴线噪声，过宽≈不是横盘箱体。
    height_pct = (upper - lower) / lower
    if height_pct < min_height_pct or height_pct > max_height_pct:
        return (False, upper, lower, upper_touches, lower_touches)

    lo_band = lower * (1 - tol)
    hi_band = upper * (1 + tol)
    inside = sum(1 for c in closes if lo_band <= c <= hi_band)
    if closes and inside / len(closes) < inside_ratio:
        return (False, upper, lower, upper_touches, lower_touches)

    return (True, upper, lower, upper_touches, lower_touches)


def detect_box_breakout(
    df: pd.DataFrame,
    *,
    swing_k: int = 3,
    neckline_tolerance: float = 0.03,
    min_touches: int = 2,
    box_min_days: int = 30,
    box_max_days: int = 60,
    breakout_buffer: float = 0.0,
    inside_ratio: float = 0.8,
    min_box_height_pct: float = 0.03,
    max_box_height_pct: float = 0.30,
    high_col: str = "high",
    low_col: str = "low",
    close_col: str = "close",
) -> BoxBreakoutResult:
    """识别单只股票最近的有效箱体并判断最后一根是否收盘突破。"""
    if int(swing_k) < 1:
        raise ValueError(f"swing_k 必须 ≥ 1: {swing_k}")
    if int(min_touches) < 2:
        raise ValueError(f"min_touches 必须 ≥ 2: {min_touches}")
    if int(box_min_days) > int(box_max_days):
        raise ValueError(f"box_min_days 不能大于 box_max_days: {box_min_days} > {box_max_days}")
    if not (0.0 <= float(breakout_buffer) <= 0.1):
        raise ValueError(f"breakout_buffer 必须在 [0, 0.1] 区间: {breakout_buffer}")
    if not (0.0 < float(neckline_tolerance) < 1.0):
        raise ValueError(f"neckline_tolerance 必须在 (0, 1) 区间: {neckline_tolerance}")
    if not (0.0 < float(inside_ratio) <= 1.0):
        raise ValueError(f"inside_ratio 必须在 (0, 1] 区间: {inside_ratio}")
    if not (0.0 <= float(min_box_height_pct) < float(max_box_height_pct)):
        raise ValueError(
            f"需要 0 <= min_box_height_pct < max_box_height_pct: "
            f"{min_box_height_pct} / {max_box_height_pct}"
        )
    for col in (high_col, low_col, close_col):
        if col not in df.columns:
            raise ValueError(f"缺少价格列: {col}")
    if "code" in df.columns and df["code"].nunique(dropna=True) > 1:
        raise ValueError("detect_box_breakout 仅支持单只股票，请按 code 分组后逐只调用")

    swing_k = int(swing_k)
    min_touches = int(min_touches)
    box_min_days = int(box_min_days)
    box_max_days = int(box_max_days)
    tol = float(neckline_tolerance)

    sort_cols = ["date"] if "code" not in df.columns else ["code", "date"]
    work = df.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce", format="mixed")
    for col in (high_col, low_col, close_col):
        work[col] = pd.to_numeric(work[col], errors="coerce")
    if work["date"].isna().any():
        raise ValueError("无效 date: 存在无法解析的交易日期")
    if work[[high_col, low_col, close_col]].isna().any().any():
        raise ValueError("无效价格: high/low/close 存在空值或非数字")
    work = work.sort_values(sort_cols).reset_index(drop=True)

    def fail(reason: str) -> BoxBreakoutResult:
        return BoxBreakoutResult(
            passed=False,
            has_box=False,
            breakout=False,
            upper=None,
            lower=None,
            upper_touches=0,
            lower_touches=0,
            box_days=0,
            reason=reason,
        )

    n = len(work)
    # 需要至少 box_min_days 根箱体 + 1 根突破候选。
    if n < box_min_days + 1:
        return fail("insufficient_history")

    pre = work.iloc[:-1]
    breakout_close = float(work.iloc[-1][close_col])

    def result_for(
        *,
        breakout: bool,
        upper: float,
        lower: float,
        up_t: int,
        lo_t: int,
        length: int,
    ) -> BoxBreakoutResult:
        return BoxBreakoutResult(
            passed=breakout,
            has_box=True,
            breakout=breakout,
            upper=upper,
            lower=lower,
            upper_touches=up_t,
            lower_touches=lo_t,
            box_days=length,
            reason="ok" if breakout else "no_breakout",
        )

    max_len = min(box_max_days, len(pre))
    nearest_valid: BoxBreakoutResult | None = None
    for length in range(box_min_days, max_len + 1):
        window = pre.iloc[-length:]
        valid, upper, lower, up_t, lo_t = _evaluate_box(
            window,
            swing_k=swing_k,
            tol=tol,
            min_touches=min_touches,
            inside_ratio=float(inside_ratio),
            min_height_pct=float(min_box_height_pct),
            max_height_pct=float(max_box_height_pct),
            high_col=high_col,
            low_col=low_col,
            close_col=close_col,
        )
        if valid:
            breakout = breakout_close > upper * (1 + float(breakout_buffer))
            candidate = result_for(
                breakout=breakout,
                upper=upper,
                lower=lower,
                up_t=up_t,
                lo_t=lo_t,
                length=length,
            )
            if breakout:
                return candidate
            if nearest_valid is None:
                nearest_valid = candidate

    if nearest_valid is not None:
        return nearest_valid

    return fail("no_valid_box")
