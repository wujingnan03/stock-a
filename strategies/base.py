"""S1: 策略接口与标准输出结构。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import pandas as pd


class Strategy(Protocol):
    """策略插件协议；pipeline 只依赖该接口。"""

    name: str

    def run(
        self,
        *,
        daily_by_code: dict[str, pd.DataFrame],
        rankings: pd.DataFrame,
        members: pd.DataFrame,
        signal_date,
        stock_names: dict[str, str] | None = None,
    ) -> "StrategyRunResult":
        ...


@dataclass
class StepSummary:
    """单个过滤步骤的输入/通过/失败统计。"""

    name: str
    input_count: int
    passed_count: int
    failed_reasons: dict[str, int] = field(default_factory=dict)

    @property
    def failed_count(self) -> int:
        return self.input_count - self.passed_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "input_count": self.input_count,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "failed_reasons": dict(self.failed_reasons),
        }


@dataclass
class StrategyRunResult:
    """策略运行结果；pipeline/CLI 会在外层补 run_id/status。"""

    strategy: str
    signal_date: str
    steps: list[StepSummary]
    signals: list[dict[str, Any]]
    rejected: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "signal_date": self.signal_date,
            "steps": [step.to_dict() for step in self.steps],
            "signals": self.signals,
            "rejected": self.rejected,
        }
