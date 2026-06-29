"""标准数据模型：定义系统内部统一的日线字段、类型与复权口径。

策略与因子只依赖这里定义的标准字段，不直接使用各数据源的原始（中文）列名。
这样切换数据源时只需在 provider 层做映射，factors/ 与 strategies/ 不受影响。
"""
from __future__ import annotations

import pandas as pd

# ---- 复权口径 ----
ADJUST_QFQ = "qfq"   # 前复权（策略默认）
ADJUST_HFQ = "hfq"   # 后复权
ADJUST_NONE = "none"  # 不复权
VALID_ADJUST = {ADJUST_QFQ, ADJUST_HFQ, ADJUST_NONE}

# ---- 日线标准字段 ----
# 必填列：所有数据源都必须提供，缺失即视为阻断级问题。
REQUIRED_DAILY_COLUMNS = ["date", "code", "open", "high", "low", "close", "volume"]

# 可选列：部分数据源提供；缺失允许，但不可乱填。
# volume 单位统一为“股”，amount 单位统一为“元”。
OPTIONAL_DAILY_COLUMNS = ["amount", "turnover", "source", "adjust", "fetched_at"]

ALL_DAILY_COLUMNS = REQUIRED_DAILY_COLUMNS + OPTIONAL_DAILY_COLUMNS

# 标准类型（用于构造与校验）
DAILY_DTYPES = {
    "date": "datetime64[ns]",
    "code": "object",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "float64",
    "amount": "float64",
    "turnover": "float64",
    "source": "object",
    "adjust": "object",
    "fetched_at": "datetime64[ns]",
}


def empty_daily() -> pd.DataFrame:
    """返回带标准列与类型的空日线 DataFrame。"""
    df = pd.DataFrame({col: pd.Series(dtype=DAILY_DTYPES[col]) for col in ALL_DAILY_COLUMNS})
    return df


def validate_daily(df: pd.DataFrame, *, require_optional: bool = False) -> list[str]:
    """校验日线 DataFrame 是否符合标准 schema。

    返回问题列表（空列表表示通过）。这里只做“结构级”校验（列是否存在、
    类型是否兼容、是否有未知列）；价格关系、缺口等“质量级”校验放在 D5 的 quality.py。

    require_optional=True 时，可选列也必须存在（用于落盘前的严格检查）。
    """
    issues: list[str] = []

    for col in REQUIRED_DAILY_COLUMNS:
        if col not in df.columns:
            issues.append(f"缺少必填列: {col}")

    if require_optional:
        for col in OPTIONAL_DAILY_COLUMNS:
            if col not in df.columns:
                issues.append(f"缺少可选列(严格模式): {col}")

    unknown = [c for c in df.columns if c not in ALL_DAILY_COLUMNS]
    if unknown:
        issues.append(f"存在未知列(疑似未做字段映射): {unknown}")

    # 数值列类型校验
    for col in ["open", "high", "low", "close", "volume", "amount", "turnover"]:
        if col in df.columns and not pd.api.types.is_numeric_dtype(df[col]):
            issues.append(f"列 {col} 应为数值类型，实际为 {df[col].dtype}")

    if "date" in df.columns and not pd.api.types.is_datetime64_any_dtype(df["date"]):
        issues.append(f"列 date 应为日期类型，实际为 {df['date'].dtype}")

    if "adjust" in df.columns and len(df) > 0:
        bad = set(df["adjust"].dropna().unique()) - VALID_ADJUST
        if bad:
            issues.append(f"adjust 取值非法: {bad}，允许 {VALID_ADJUST}")

    return issues
