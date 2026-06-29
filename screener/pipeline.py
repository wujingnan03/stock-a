"""S1: 策略加载与选股流水线。"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from data.providers.base import ProviderError
from data.store import ParquetStore
from strategies.box_breakout import BoxBreakoutStrategy
from strategies.base import Strategy


STRATEGY_REGISTRY = {
    "box_breakout": lambda settings: BoxBreakoutStrategy(settings),
}


def register_strategy(name: str, factory) -> None:
    """注册策略工厂；测试/后续插件可注册新策略而不修改 box_breakout.py。"""
    key = (name or "").strip().lower()
    if not key:
        raise ValueError("策略名不能为空")
    STRATEGY_REGISTRY[key] = factory


def load_strategy(name: str, settings: dict | None = None) -> Strategy:
    key = (name or "").strip().lower()
    if key in STRATEGY_REGISTRY:
        return STRATEGY_REGISTRY[key](settings)
    raise ValueError(f"未知策略: {name}")


def run_screen(
    settings: dict,
    *,
    strategy_name: str = "box_breakout",
    signal_date=None,
    store: ParquetStore | None = None,
    concept_provider=None,
) -> dict:
    """运行一次选股并写入 run JSON。

    生产路径由 `main.py screen` 调用；测试可注入 store / concept_provider。
    """
    store = store or ParquetStore.from_settings(settings)
    strategy = load_strategy(strategy_name, settings)
    cfg = ((settings or {}).get("strategy") or {}).get("box_breakout", {})
    theme_days = int(cfg.get("theme_consecutive_days", 3))
    theme_top_n = int(cfg.get("theme_top_n", 5))

    daily_by_code = _load_daily_by_code(store)
    if not daily_by_code:
        raise ProviderError("无本地日线数据：请先运行 update")
    inferred_date = _infer_signal_date(daily_by_code)
    signal_ts = pd.Timestamp(signal_date) if signal_date is not None else inferred_date
    if signal_ts is None:
        signal_ts = pd.Timestamp.today().normalize()

    rankings = store.read_concept_rankings_until(signal_ts, limit=theme_days)
    if _ranking_day_count(rankings) >= theme_days and concept_provider is None:
        from data.providers.factory import get_concept_provider

        concept_provider = get_concept_provider(settings)
    members = (
        _load_theme_members(rankings, concept_provider, top_n=theme_top_n)
        if _ranking_day_count(rankings) >= theme_days
        else pd.DataFrame(columns=["concept_code", "code", "name"])
    )

    result = strategy.run(
        daily_by_code=daily_by_code,
        rankings=rankings,
        members=members,
        signal_date=signal_ts,
    ).to_dict()

    run_id = _run_id(strategy.name, signal_ts)
    payload = {
        "status": "ok",
        "run_id": run_id,
        **result,
        "summary": {
            "input": result["steps"][0]["input_count"] if result["steps"] else 0,
            "selected": len(result["signals"]),
            "rejected": len(result["rejected"]),
        },
    }
    store.write_run_result(run_id, payload)
    return payload


def _load_daily_by_code(store: ParquetStore) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for code in store.list_daily_codes():
        df = store.read_daily(code)
        if df is not None and len(df) > 0:
            out[code] = df
    return out


def _infer_signal_date(daily_by_code: dict[str, pd.DataFrame]) -> pd.Timestamp | None:
    dates: list[pd.Timestamp] = []
    for df in daily_by_code.values():
        if "date" not in df.columns or len(df) == 0:
            continue
        parsed = pd.to_datetime(df["date"], errors="coerce").dropna()
        if len(parsed) > 0:
            dates.append(pd.Timestamp(parsed.max()))
    return max(dates) if dates else None


def _load_theme_members(rankings: pd.DataFrame, concept_provider, *, top_n: int) -> pd.DataFrame:
    if concept_provider is None or rankings is None or len(rankings) == 0:
        return pd.DataFrame(columns=["concept_code", "code", "name"])

    concepts = _potential_hot_concepts(rankings, top_n=top_n)
    frames: list[pd.DataFrame] = []
    for concept in concepts:
        members = concept_provider.get_concept_members(concept)
        if members is not None and len(members) > 0:
            frames.append(members)
    if not frames:
        return pd.DataFrame(columns=["concept_code", "code", "name"])
    return pd.concat(frames, ignore_index=True).drop_duplicates(subset=["concept_code", "code"])


def _potential_hot_concepts(rankings: pd.DataFrame, *, top_n: int) -> list[str]:
    rk = rankings.copy()
    if "concept_code" not in rk.columns:
        return []
    if "rank" in rk.columns:
        rank = pd.to_numeric(rk["rank"], errors="coerce")
        top = rk[rank <= int(top_n)]
        return sorted(str(v) for v in top["concept_code"].dropna().unique())
    if "date" in rk.columns and "pct_change" in rk.columns:
        rk["date"] = pd.to_datetime(rk["date"], errors="coerce")
        frames = [day.sort_values("pct_change", ascending=False).head(int(top_n)) for _, day in rk.groupby("date")]
        if frames:
            top = pd.concat(frames, ignore_index=True)
            return sorted(str(v) for v in top["concept_code"].dropna().unique())
    return sorted(str(v) for v in rk["concept_code"].dropna().unique())


def _ranking_day_count(rankings: pd.DataFrame) -> int:
    if rankings is None or len(rankings) == 0 or "date" not in rankings.columns:
        return 0
    return int(pd.to_datetime(rankings["date"], errors="coerce").dropna().nunique())


def _run_id(strategy_name: str, signal_ts: pd.Timestamp) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{strategy_name}_{signal_ts.strftime('%Y%m%d')}_{now}"
