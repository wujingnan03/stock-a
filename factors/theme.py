"""F4: 热点题材因子。

判断「概念连续 N 个交易日进入涨幅榜前 M」并映射到成分个股：

1. 取概念榜历史中截至 `as_of`（默认最后一天）的最近 `consecutive_days` 个快照日。
2. 概念在这些日子里每天都进前 `top_n` 名才算热点。
3. 热点概念经成分映射得到热点个股；成分缺失的热点概念记入降级原因。

只产出结构化结果，不做 IO（概念榜/成分由调用方从 ParquetStore/Provider 读入），
也不做多因子组合（留给策略层）。`top_n`/`consecutive_days` 由调用方按 config 的
`strategy.box_breakout.theme_top_n / theme_consecutive_days` 传入。

已知简化：连续性按「最近 N 个快照日」判定，不额外用交易日历校验日期相邻性；
若快照本身缺某交易日，连续性判断可能跨缺口（留待后续增强）。
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class ThemeResult:
    as_of: pd.Timestamp | None
    hot_concepts: list[str]  # 连续 top_n 的概念码（按概念码排序）
    reason: str  # ok | no_hot_concept | insufficient_theme_history
    missing_member_concepts: list[str]  # 热点但无成分映射的概念码（降级）
    hot_stocks: pd.DataFrame  # 列：code, theme_concepts(list[str])


def _empty_hot_stocks() -> pd.DataFrame:
    return pd.DataFrame({"code": pd.Series(dtype="object"), "theme_concepts": pd.Series(dtype="object")})


def add_theme_factor(
    rankings: pd.DataFrame,
    members: pd.DataFrame,
    *,
    top_n: int = 5,
    consecutive_days: int = 3,
    as_of=None,
) -> ThemeResult:
    """计算热点题材因子。

    rankings 列：date, concept_code, (rank 可选), pct_change。
    members 列：concept_code, code。
    """
    if int(top_n) < 1:
        raise ValueError(f"top_n 必须 ≥ 1: {top_n}")
    if int(consecutive_days) < 1:
        raise ValueError(f"consecutive_days 必须 ≥ 1: {consecutive_days}")
    top_n = int(top_n)
    consecutive_days = int(consecutive_days)

    rk = rankings.copy()
    if "date" not in rk.columns or "concept_code" not in rk.columns:
        raise ValueError("rankings 必须含 date 与 concept_code 列")
    rk["date"] = pd.to_datetime(rk["date"], errors="coerce")
    rk = rk.dropna(subset=["date"])

    if len(rk) == 0:
        return ThemeResult(None, [], "insufficient_theme_history", [], _empty_hot_stocks())

    if as_of is not None:
        rk = rk[rk["date"] <= pd.to_datetime(as_of)]

    all_dates = sorted(rk["date"].unique())
    if len(all_dates) == 0:
        return ThemeResult(None, [], "insufficient_theme_history", [], _empty_hot_stocks())

    window_dates = all_dates[-consecutive_days:]
    as_of_date = pd.Timestamp(window_dates[-1])

    if len(window_dates) < consecutive_days:
        return ThemeResult(as_of_date, [], "insufficient_theme_history", [], _empty_hot_stocks())

    window = rk[rk["date"].isin(window_dates)].copy()

    # 每个快照日内的前 top_n 概念：按天判定——该天 rank 完整则用 rank，
    # 否则该天按 pct_change 降序回退（避免个别天 rank 缺值导致整窗口径切换）。
    top_by_day: list[set] = []
    for d in window_dates:
        day = window[window["date"] == d]
        day_rank = pd.to_numeric(day["rank"], errors="coerce") if "rank" in day.columns else None
        if day_rank is not None and not day_rank.isna().any():
            top = day[day_rank <= top_n]["concept_code"]
        else:
            if "pct_change" not in day.columns:
                raise ValueError("rankings 缺少 rank 与 pct_change，无法判定前 N 名")
            top = day.sort_values("pct_change", ascending=False)["concept_code"].head(top_n)
        top_by_day.append(set(top.tolist()))

    # 每天都在前 top_n 的概念才是热点。
    hot = set(top_by_day[0])
    for s in top_by_day[1:]:
        hot &= s
    hot_concepts = sorted(hot)

    if not hot_concepts:
        return ThemeResult(as_of_date, [], "no_hot_concept", [], _empty_hot_stocks())

    # 映射成分个股；记录缺成分的热点概念。
    mem = members if members is not None else pd.DataFrame()
    has_members = len(mem) > 0 and {"concept_code", "code"}.issubset(mem.columns)

    code_to_concepts: dict[str, set] = {}
    missing: list[str] = []
    for concept in hot_concepts:
        if has_members:
            codes = mem[mem["concept_code"] == concept]["code"].dropna().tolist()
        else:
            codes = []
        if not codes:
            missing.append(concept)
            continue
        for code in codes:
            code_to_concepts.setdefault(code, set()).add(concept)

    if code_to_concepts:
        hot_stocks = pd.DataFrame(
            {
                "code": list(code_to_concepts.keys()),
                "theme_concepts": [sorted(v) for v in code_to_concepts.values()],
            }
        ).sort_values("code").reset_index(drop=True)
    else:
        hot_stocks = _empty_hot_stocks()

    return ThemeResult(as_of_date, hot_concepts, "ok", missing, hot_stocks)
