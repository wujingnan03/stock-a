"""数据质量检查（单只股票日线）。

把“能不能用于量化”变成明确结论，分三级：
- block（阻断）：数据结构/合法性问题，绝不进入存储与策略。
- warn（告警）：可疑但不必然阻断，进报告供人工判断。
- skip（跳过）：数据本身没错，但不适合参与策略（历史不足/长期停牌），进跳过清单。

阈值来自 config 的 quality 段（max_daily_change / min_history_days），可传 quality_cfg 覆盖。
价格合理性等结构问题在此判定；字段映射/单位统一已在 provider/cleaner 完成。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from data.schema import REQUIRED_DAILY_COLUMNS, VALID_ADJUST

# 质检级别
LEVEL_BLOCK = "block"
LEVEL_WARN = "warn"
LEVEL_SKIP = "skip"

# 默认阈值（与 config/settings.yaml 的 quality 段一致）
DEFAULT_MAX_DAILY_CHANGE = 0.22
DEFAULT_MIN_HISTORY_DAYS = 80


@dataclass
class QualityIssue:
    level: str
    rule: str
    message: str
    detail: dict = field(default_factory=dict)


@dataclass
class QualityResult:
    code: str
    blocked: bool
    skipped: bool
    issues: list[QualityIssue]
    stats: dict

    @property
    def passed(self) -> bool:
        """未被阻断即视为“可入库”（skip 仍可入库，只是不参与策略）。"""
        return not self.blocked


def _resolve_cfg(quality_cfg: dict | None) -> tuple[float, int]:
    cfg = quality_cfg or {}
    max_change = cfg.get("max_daily_change", DEFAULT_MAX_DAILY_CHANGE)
    min_history = cfg.get("min_history_days", DEFAULT_MIN_HISTORY_DAYS)
    return float(max_change), int(min_history)


def evaluate_daily(
    df: pd.DataFrame,
    *,
    quality_cfg: dict | None = None,
    trade_calendar: pd.DataFrame | None = None,
) -> QualityResult:
    """对单只股票日线做质检，返回 QualityResult。

    trade_calendar 提供时（含 date 列）会额外检查缺失交易日（告警级）。
    """
    max_change, min_history = _resolve_cfg(quality_cfg)
    issues: list[QualityIssue] = []

    # 缺必填列：阻断
    missing = [c for c in REQUIRED_DAILY_COLUMNS if c not in df.columns]
    if missing:
        issues.append(QualityIssue(LEVEL_BLOCK, "MISSING_REQUIRED",
                                   f"缺少必填列: {missing}", {"columns": missing}))
        # 缺列时无法继续逐行检查，直接返回阻断
        code = str(df["code"].iloc[0]) if "code" in df.columns and len(df) else ""
        return QualityResult(code, True, False, issues, {"rows": int(len(df))})

    code = str(df["code"].iloc[0]) if len(df) else ""
    rows = int(len(df))
    stats: dict = {"rows": rows, "code": code}
    date = pd.to_datetime(df["date"], errors="coerce")
    if rows:
        valid_date = date.dropna()
        if len(valid_date):
            stats["start"] = str(valid_date.min().date())
            stats["end"] = str(valid_date.max().date())
        if "source" in df.columns:
            stats["source"] = str(df["source"].iloc[0])

    if rows == 0:
        issues.append(QualityIssue(LEVEL_BLOCK, "EMPTY", "无任何数据行", {}))
        return QualityResult(code, True, False, issues, stats)

    # 日期无法解析：阻断
    n_bad_date = int(date.isna().sum())
    if n_bad_date:
        issues.append(QualityIssue(LEVEL_BLOCK, "DATE_UNPARSEABLE",
                                   f"{n_bad_date} 行日期无法解析", {"count": n_bad_date}))

    # 同股同日重复：阻断
    n_dup = int(df.duplicated(subset=["code", "date"]).sum())
    if n_dup:
        issues.append(QualityIssue(LEVEL_BLOCK, "DUPLICATE_DATE",
                                   f"{n_dup} 条重复交易日", {"count": n_dup}))

    price_cols = ["open", "high", "low", "close"]
    price = df[price_cols].apply(pd.to_numeric, errors="coerce")

    # 价格缺失：阻断
    n_missing_price = int(price.isna().any(axis=1).sum())
    if n_missing_price:
        issues.append(QualityIssue(LEVEL_BLOCK, "MISSING_PRICE",
                                   f"{n_missing_price} 行存在价格缺失或无法转数值",
                                   {"count": n_missing_price}))

    # high < low：阻断
    n_hl = int((price["high"] < price["low"]).sum())
    if n_hl:
        issues.append(QualityIssue(LEVEL_BLOCK, "HIGH_LT_LOW",
                                   f"{n_hl} 行 high<low", {"count": n_hl}))

    # 非正价格：阻断
    n_nonpos = int((price <= 0).any(axis=1).sum())
    if n_nonpos:
        issues.append(QualityIssue(LEVEL_BLOCK, "NON_POSITIVE_PRICE",
                                   f"{n_nonpos} 行存在非正价格", {"count": n_nonpos}))

    # open/close 应处于当日 high/low 区间内：阻断
    n_range = int(
        (
            (price["open"] > price["high"])
            | (price["open"] < price["low"])
            | (price["close"] > price["high"])
            | (price["close"] < price["low"])
        ).sum()
    )
    if n_range:
        issues.append(QualityIssue(LEVEL_BLOCK, "OHLC_OUT_OF_RANGE",
                                   f"{n_range} 行 open/close 不在 high/low 区间内",
                                   {"count": n_range}))

    # 前复权字段缺失/非法：阻断
    if "adjust" not in df.columns:
        issues.append(QualityIssue(LEVEL_BLOCK, "MISSING_ADJUST", "缺少 adjust 字段", {}))
    else:
        bad_adj = set(df["adjust"].dropna().unique()) - VALID_ADJUST
        if bad_adj or df["adjust"].isna().any():
            issues.append(QualityIssue(LEVEL_BLOCK, "MISSING_ADJUST",
                                       f"adjust 非法或缺失: {bad_adj or 'NaN'}", {}))

    # 成交量为空/为 0：告警
    volume = pd.to_numeric(df["volume"], errors="coerce")
    n_zero_vol = int(((volume.isna()) | (volume <= 0)).sum())
    if n_zero_vol:
        issues.append(QualityIssue(LEVEL_WARN, "ZERO_VOLUME",
                                   f"{n_zero_vol} 行成交量为空或为 0", {"count": n_zero_vol}))

    # 单日涨跌幅异常：告警
    ordered = df.assign(_date=date, _close=price["close"]).sort_values("_date")
    pct = ordered["_close"].pct_change(fill_method=None).abs()
    n_abn = int((pct > max_change).sum())
    if n_abn:
        issues.append(QualityIssue(LEVEL_WARN, "ABNORMAL_CHANGE",
                                   f"{n_abn} 行单日涨跌幅超过 {max_change:.0%}",
                                   {"count": n_abn, "threshold": max_change}))

    # 历史不足策略窗口：跳过
    skipped = False
    if rows < min_history:
        issues.append(QualityIssue(LEVEL_SKIP, "INSUFFICIENT_HISTORY",
                                   f"历史 {rows} 天 < 最低 {min_history} 天",
                                   {"rows": rows, "min": min_history}))
        skipped = True

    # 全期停牌（成交量全为 0/空）：跳过
    if n_zero_vol == rows:
        issues.append(QualityIssue(LEVEL_SKIP, "SUSPENDED", "全期无成交，疑似长期停牌", {}))
        skipped = True

    # 缺失交易日：告警（需提供交易日历）
    if trade_calendar is not None and len(trade_calendar):
        cal = pd.to_datetime(trade_calendar["date"])
        lo, hi = date.min(), date.max()
        expected = set(cal[(cal >= lo) & (cal <= hi)])
        actual = set(date.dropna())
        n_missing = len(expected - actual)
        if n_missing:
            issues.append(QualityIssue(LEVEL_WARN, "MISSING_TRADING_DAYS",
                                       f"区间内缺失 {n_missing} 个交易日",
                                       {"count": n_missing}))

    blocked = any(i.level == LEVEL_BLOCK for i in issues)
    return QualityResult(code, blocked, skipped, issues, stats)
