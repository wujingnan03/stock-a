"""D6-2: 数据更新编排（日线增量）。

本模块只负责编排“股票列表/交易日历 -> 逐只拉日线 -> 清洗 -> 质检 -> 入库
-> 质检报告 -> data_snapshot.json”。概念榜落盘留到 D6-3，CLI 接线留到 D6-4。
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pandas as pd

from config_loader import PROJECT_ROOT
from data.cleaner import clean_daily
from data.providers.factory import get_concept_provider, get_quote_provider
from data.quality import LEVEL_WARN, QualityResult, evaluate_daily
from data.schema import ADJUST_QFQ
from data.store import ParquetStore
from report.quality_report import (
    build_quality_report,
    write_quality_report_html,
    write_quality_report_json,
)

DEFAULT_FULL_HISTORY_START = "20200101"
DEFAULT_REFETCH_WINDOW_DAYS = 10
DEFAULT_MAX_FAIL_RATIO = 0.3
DEFAULT_MIN_OVERLAP_DAYS = 3
logger = logging.getLogger(__name__)


def _ymd(value) -> str:
    return pd.Timestamp(value).strftime("%Y%m%d")


def _paths(settings: dict | None) -> dict:
    return (settings or {}).get("paths", {}) if isinstance(settings, dict) else {}


def _update_cfg(settings: dict | None) -> dict:
    return (settings or {}).get("update", {}) if isinstance(settings, dict) else {}


def _quality_cfg(settings: dict | None) -> dict:
    return (settings or {}).get("quality", {}) if isinstance(settings, dict) else {}


def _data_cfg(settings: dict | None) -> dict:
    return (settings or {}).get("data", {}) if isinstance(settings, dict) else {}


def _prepare_calendar(provider, today) -> pd.DataFrame:
    calendar = provider.get_trade_calendar()
    if calendar is None or len(calendar) == 0:
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
    out = pd.DataFrame({"date": pd.to_datetime(calendar["date"], errors="coerce")})
    out = out.dropna().sort_values("date").drop_duplicates().reset_index(drop=True)
    if today is not None:
        cutoff = pd.Timestamp(today).normalize()
        out = out[out["date"] <= cutoff].reset_index(drop=True)
    return out


def _last_open_on_or_before(calendar: pd.DataFrame, date: pd.Timestamp) -> int | None:
    dates = pd.to_datetime(calendar["date"])
    eligible = dates[dates <= pd.Timestamp(date).normalize()]
    if len(eligible) == 0:
        return None
    last = eligible.max()
    matches = calendar.index[dates == last]
    return int(matches[-1]) if len(matches) else None


def _start_for_code(
    *,
    store: ParquetStore,
    code: str,
    calendar: pd.DataFrame,
    full_history_start: str,
    refetch_window_days: int,
) -> pd.Timestamp:
    """按本地最后日期和交易日历计算本次拉取起点。"""
    dates = pd.to_datetime(calendar["date"])
    full_start = pd.Timestamp(full_history_start)
    full_candidates = calendar.index[dates >= full_start.normalize()]
    full_idx = int(full_candidates[0]) if len(full_candidates) else 0

    last = store.last_date(code)
    if last is None:
        return dates.iloc[full_idx]

    last_idx = _last_open_on_or_before(calendar, last)
    if last_idx is None:
        return dates.iloc[full_idx]
    start_idx = max(full_idx, last_idx - int(refetch_window_days))
    return dates.iloc[start_idx]


def _full_start_date(calendar: pd.DataFrame, full_history_start: str) -> pd.Timestamp:
    """全量起点对应的首个交易日（用于整段重拉重锚）。"""
    dates = pd.to_datetime(calendar["date"])
    full_start = pd.Timestamp(full_history_start)
    candidates = calendar.index[dates >= full_start.normalize()]
    idx = int(candidates[0]) if len(candidates) else 0
    return dates.iloc[idx]


def _precheck_full_reason(existing: pd.DataFrame, provider_name: str, adjust: str) -> str | None:
    """取数前判断是否必须整段重拉（与具体数据源无关）。

    - 无本地数据：首次全量（no_local_data）。
    - 换数据源：库内 source 与当前 provider 不同，qfq 跨源锚不同不可拼接（source_changed）。
    - 改复权口径：库内 adjust 与配置不同，避免混合口径序列（adjust_changed）。
    """
    if existing is None or len(existing) == 0:
        return "no_local_data"
    if "source" in existing.columns:
        sources = {str(v) for v in existing["source"].dropna().unique()}
        if sources and (len(sources) > 1 or str(provider_name) not in sources):
            return "source_changed"
    if "adjust" in existing.columns:
        adjusts = {str(v) for v in existing["adjust"].dropna().unique()}
        if adjusts and (len(adjusts) > 1 or str(adjust) not in adjusts):
            return "adjust_changed"
    return None


def _overlap_reason(
    existing: pd.DataFrame,
    fetched: pd.DataFrame,
    *,
    rtol: float = 1e-3,
    spread_tol: float = 1e-2,
    min_overlap_days: int = DEFAULT_MIN_OVERLAP_DAYS,
) -> str | None:
    """用重叠交易日的收盘价判断是否发生 qfq 锚漂移。

    qfq 重锚是“历史价整体乘同一系数”，故重叠日 new/old 比值近似常数且偏离 1 → anchor_drift；
    比值不一致（个别修正）不算重锚，交给窗口覆盖即可。无重叠/重叠样本过少则无法校验。
    """
    if existing is None or len(existing) == 0:
        return None
    merged = existing[["date", "close"]].merge(
        fetched[["date", "close"]], on="date", suffixes=("_old", "_new")
    )
    if len(merged) == 0:
        return "no_overlap"
    old = pd.to_numeric(merged["close_old"], errors="coerce")
    new = pd.to_numeric(merged["close_new"], errors="coerce")
    mask = old.notna() & new.notna() & (old != 0)
    if not mask.any():
        return None
    if int(mask.sum()) < int(min_overlap_days):
        return "insufficient_overlap"
    ratios = (new[mask] / old[mask]).to_numpy()
    mean_ratio = float(ratios.mean())
    if mean_ratio == 0:
        return None
    spread = float(ratios.max() - ratios.min()) / abs(mean_ratio)
    if abs(mean_ratio - 1.0) > rtol and spread <= spread_tol:
        return "anchor_drift"
    return None


def _assert_full_refetch_covers_existing(
    *,
    existing: pd.DataFrame,
    cleaned: pd.DataFrame,
    code: str,
) -> None:
    """整段替换前保护：新全量必须覆盖旧历史所有交易日，避免静默丢历史。

    仅校验首尾会漏掉“端点一致但中间缺日”的情况，故用子集校验：
    旧数据的每个交易日都必须出现在新数据里，否则不替换。
    """
    if existing is None or len(existing) == 0:
        return
    old_dates = set(pd.to_datetime(existing["date"], errors="coerce").dropna())
    new_dates = set(pd.to_datetime(cleaned["date"], errors="coerce").dropna())
    if not old_dates:
        return
    missing = old_dates - new_dates
    if missing:
        sample = sorted(missing)
        raise RuntimeError(
            f"{code} 整段重拉结果不完整：缺失 {len(missing)} 个旧交易日"
            f"（如 {sample[0].date()}），拒绝整段替换以免丢历史"
        )


def _quality_dir(settings: dict | None, *, root: Path) -> Path:
    return root / _paths(settings).get("quality", "data/quality")


def _result_has_warning(result: QualityResult) -> bool:
    return any(issue.level == LEVEL_WARN for issue in result.issues)


def _save_concept_ranking(
    settings: dict,
    *,
    concept_provider,
    store: ParquetStore,
    end_date: pd.Timestamp,
) -> dict:
    """落盘当日概念涨跌幅榜快照（非致命：失败只记录，不影响日线更新）。"""
    info = {"saved": False, "date": str(pd.Timestamp(end_date).date()), "rows": 0, "error": None}
    try:
        provider = concept_provider or get_concept_provider(settings)
        ranking = provider.get_concept_ranking(_ymd(end_date))
        path = store.write_concept_ranking(ranking, end_date)
        if path is not None:
            info["saved"] = True
            info["rows"] = int(len(ranking))
    except Exception as exc:  # noqa: BLE001 - 概念榜失败不应阻断日线主流程
        info["error"] = str(exc)
    return info


def run_update(
    settings: dict | None = None,
    *,
    quote_provider=None,
    concept_provider=None,
    store: ParquetStore | None = None,
    today=None,
) -> dict:
    """执行一次日线增量更新，返回机器可读摘要。

    参数注入仅用于测试；生产路径默认通过 factory 和 settings 构造。
    """
    settings = settings or {}
    dcfg = _data_cfg(settings)
    ucfg = _update_cfg(settings)
    full_history_start = str(ucfg.get("full_history_start", DEFAULT_FULL_HISTORY_START))
    refetch_window_days = int(ucfg.get("refetch_window_days", DEFAULT_REFETCH_WINDOW_DAYS))
    max_fail_ratio = float(ucfg.get("max_fail_ratio", DEFAULT_MAX_FAIL_RATIO))
    adjust = dcfg.get("adjust", ADJUST_QFQ)

    provider = quote_provider or get_quote_provider(settings)
    store = store or ParquetStore.from_settings(settings)
    root = store.root if store is not None else Path(PROJECT_ROOT)

    stock_list = provider.get_stock_list()
    calendar = _prepare_calendar(provider, today)
    if len(calendar) == 0:
        raise RuntimeError("交易日历为空，无法更新数据")

    end_date = pd.to_datetime(calendar["date"]).max()
    full_start = _full_start_date(calendar, full_history_start)
    provider_name = getattr(provider, "name", dcfg.get("source", ""))
    trade_calendar = calendar[["date"]]
    quality_cfg = _quality_cfg(settings)
    results: list[QualityResult] = []
    failures: list[dict] = []
    stored_codes: list[str] = []
    empty_codes: list[str] = []
    refetch: list[dict] = []          # 触发整段重拉重锚的股票及原因
    unverified_codes: list[str] = []  # 无重叠无法校验锚的股票（保守不整段重拉，仅记录）

    total = int(len(stock_list))
    logger.info(
        "开始更新日线：total=%s source=%s adjust=%s end_date=%s",
        total,
        provider_name,
        adjust,
        str(pd.Timestamp(end_date).date()),
    )

    for idx, (_, stock) in enumerate(stock_list.iterrows(), start=1):
        code = str(stock["code"])
        raw_name = stock.get("name", "")
        name = "" if pd.isna(raw_name) else str(raw_name)
        existing = store.read_daily(code)
        # 取数前判断：换源/改口径/首次 -> 必须整段重拉（从全量起点取）
        reason = _precheck_full_reason(existing, provider_name, adjust)
        try:
            if reason is not None:
                start_date = full_start
            else:
                start_date = _start_for_code(
                    store=store,
                    code=code,
                    calendar=calendar,
                    full_history_start=full_history_start,
                    refetch_window_days=refetch_window_days,
                )
            fetched = provider.get_daily(code, _ymd(start_date), _ymd(end_date), adjust=adjust)
            # 取到空表属“数据状态”（窗口内停牌/无新数据），不算取数失败，不参与换源判断
            if fetched is None or len(fetched) == 0:
                empty_codes.append(code)
                continue
            cleaned = clean_daily(fetched)

            # 取数后判断：窗口重叠日比对锚漂移（仅增量路径需要）
            if reason is None and len(existing):
                overlap = _overlap_reason(existing, cleaned)
                if overlap == "anchor_drift":
                    reason = "anchor_drift"
                    fetched = provider.get_daily(code, _ymd(full_start), _ymd(end_date), adjust=adjust)
                    if fetched is None or len(fetched) == 0:
                        empty_codes.append(code)
                        continue
                    cleaned = clean_daily(fetched)
                elif overlap in {"no_overlap", "insufficient_overlap"}:
                    unverified_codes.append(code)

            full_mode = reason is not None
            if full_mode:
                if reason != "no_local_data":
                    _assert_full_refetch_covers_existing(
                        existing=existing,
                        cleaned=cleaned,
                        code=code,
                    )
                candidate = cleaned
            elif len(existing) == 0:
                candidate = cleaned
            else:
                candidate = clean_daily(pd.concat([existing, cleaned], ignore_index=True))
            result = evaluate_daily(
                candidate,
                quality_cfg=quality_cfg,
                trade_calendar=trade_calendar,
            )
            results.append(result)
            if result.passed:
                store.write_daily(cleaned, replace=full_mode)
                stored_codes.append(code)
                if reason is not None and reason != "no_local_data":
                    refetch.append({"code": code, "reason": reason})
        except Exception as exc:  # noqa: BLE001 - 取数/处理失败应汇总后继续其它股票
            failures.append(
                {
                    "code": code,
                    "name": name,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                }
            )
        finally:
            if idx == 1 or idx % 50 == 0 or idx == total:
                logger.info(
                    "更新进度 %s/%s code=%s stored=%s failed=%s empty=%s",
                    idx,
                    total,
                    code,
                    len(stored_codes),
                    len(failures),
                    len(empty_codes),
                )

    failed = len(failures)
    blocked = sum(1 for r in results if r.blocked)
    skipped = sum(1 for r in results if r.skipped and not r.blocked)
    warned = sum(1 for r in results if _result_has_warning(r))
    failed_ratio = failed / total if total else 0.0
    summary = {
        "total": total,
        "attempted": total,
        "stored": len(stored_codes),
        "failed": failed,
        "empty": len(empty_codes),
        "blocked": blocked,
        "skipped": skipped,
        "warned": warned,
        "full_refetch": len(refetch),
        "unverified": len(unverified_codes),
        "failed_ratio": failed_ratio,
        "suggest_change_source": failed_ratio > max_fail_ratio,
    }
    logger.info(
        "更新完成：stored=%s failed=%s empty=%s blocked=%s skipped=%s warned=%s",
        summary["stored"],
        summary["failed"],
        summary["empty"],
        summary["blocked"],
        summary["skipped"],
        summary["warned"],
    )

    concept_info = _save_concept_ranking(
        settings, concept_provider=concept_provider, store=store, end_date=end_date
    )

    fetched_at = datetime.now().isoformat(timespec="seconds")
    report = build_quality_report(
        results,
        source=getattr(provider, "name", dcfg.get("source", "")),
        fetched_at=fetched_at,
        quality_cfg=quality_cfg,
    )
    quality_dir = _quality_dir(settings, root=root)
    quality_json = write_quality_report_json(report, quality_dir / "quality_report.json")
    quality_html = write_quality_report_html(report, quality_dir / "quality_report.html")

    snapshot = {
        "schema_version": 1,
        "generated_at": fetched_at,
        "source": getattr(provider, "name", dcfg.get("source", "")),
        "adjust": adjust,
        "update_end_date": str(pd.Timestamp(end_date).date()),
        "summary": summary,
        "concept": concept_info,
        "failures": failures,
        "empty_codes": empty_codes,
        "refetch": refetch,
        "unverified_codes": unverified_codes,
        "quality_report": str(quality_json),
        "quality_report_html": str(quality_html),
    }
    snapshot_path = store.write_snapshot(snapshot)

    status = "partial" if failed else "ok"
    return {
        "status": status,
        "source": snapshot["source"],
        "adjust": adjust,
        "update_end_date": snapshot["update_end_date"],
        "summary": summary,
        "concept": concept_info,
        "stored_codes": stored_codes,
        "failures": failures,
        "empty_codes": empty_codes,
        "refetch": refetch,
        "unverified_codes": unverified_codes,
        "quality_report": str(quality_json),
        "quality_report_html": str(quality_html),
        "snapshot": str(snapshot_path),
    }
