"""日线数据清洗（轻量校验定位）。

provider 层已完成字段映射、单位统一与排序，cleaner 不重复做映射，只做最后一道
结构兜底，保证进入存储/策略的数据 100% 符合 data.schema：

1. 列对齐：缺可选列补空；缺必填列直接报错（结构问题不放过）。
2. 类型兜底：date/fetched_at 转日期，数值列转数值。
3. 去重：同一 (code, date) 只保留一条，默认保留 fetched_at 最新的。
4. 排序：按 (code, date) 升序。

价格合法性（high<low、非正价等）属“质量级”问题，留给 D5 quality.py，不在此处理。
"""
from __future__ import annotations

import pandas as pd

from data.schema import (
    ALL_DAILY_COLUMNS,
    DAILY_DTYPES,
    OPTIONAL_DAILY_COLUMNS,
    REQUIRED_DAILY_COLUMNS,
    empty_daily,
)

_NUMERIC_COLUMNS = ["open", "high", "low", "close", "volume", "amount", "turnover"]


class CleaningError(Exception):
    """清洗阶段的结构性错误（如缺必填列）。"""


def clean_daily(df: pd.DataFrame, *, dedup_keep: str = "latest") -> pd.DataFrame:
    """清洗单/多只股票的日线 DataFrame，返回符合 schema 的结果。

    参数：
    - dedup_keep: 同一 (code, date) 重复时的保留规则：
      "latest"（默认）保留 fetched_at 最新的一条；"first"/"last" 按出现顺序保留。

    缺必填列抛 CleaningError；空输入返回带标准列的空表。
    """
    if df is None or len(df) == 0:
        return empty_daily()

    missing_required = [c for c in REQUIRED_DAILY_COLUMNS if c not in df.columns]
    if missing_required:
        raise CleaningError(f"缺少必填列: {missing_required}")

    if dedup_keep not in {"latest", "first", "last"}:
        raise CleaningError(f"非法 dedup_keep: {dedup_keep!r}，允许 latest/first/last")

    out = df.copy()

    # 补齐可选列
    for col in OPTIONAL_DAILY_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA

    # 丢弃未知列（避免污染 schema）
    out = out[[c for c in ALL_DAILY_COLUMNS if c in out.columns]]

    # 类型兜底
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    if "fetched_at" in out.columns:
        out["fetched_at"] = pd.to_datetime(out["fetched_at"], errors="coerce")
    for col in _NUMERIC_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")

    # 去重：同一 (code, date) 只保留一条
    if dedup_keep == "latest" and out["fetched_at"].notna().any():
        out = out.sort_values(["code", "date", "fetched_at"])
        out = out.drop_duplicates(subset=["code", "date"], keep="last")
    else:
        keep = "first" if dedup_keep == "first" else "last"
        out = out.drop_duplicates(subset=["code", "date"], keep=keep)

    # 最终排序与列序
    out = out.sort_values(["code", "date"]).reset_index(drop=True)
    out = out[ALL_DAILY_COLUMNS]
    # 确保空可选列也有正确 dtype
    for col in ("amount", "turnover"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(DAILY_DTYPES[col])
    return out
