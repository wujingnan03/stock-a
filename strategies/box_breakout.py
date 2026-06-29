"""S1: box_breakout 策略组合。

组合 F1-F4：
- F3 箱体/收盘突破：先确认最近信号日发生有效箱体突破。
- F2 箱体前下跌：用箱体起点之前的窗口确认阶段下跌。
- F1 均线金叉：信号日前 `cross_window` 内出现 `ma_golden_cross`。
- F4 热点题材：信号日最近 N 个概念榜快照中连续 TopN，且股票属于热点概念成分。

本模块只处理策略逻辑，不做 Parquet IO；IO 留给 `screener.pipeline`。
"""
from __future__ import annotations

from collections import Counter
from typing import Any

import pandas as pd

from factors.box import BoxBreakoutResult, detect_box_breakout
from factors.ma import add_moving_average_factors
from factors.theme import ThemeResult, add_theme_factor
from factors.trend import add_downtrend_factors
from strategies.base import StepSummary, StrategyRunResult


STEP_HISTORY = "history"
STEP_BOX = "box_breakout"
STEP_DOWNTREND = "downtrend"
STEP_MA = "ma_golden_cross"
STEP_THEME = "theme"
PASSED_STEPS = [STEP_HISTORY, STEP_BOX, STEP_DOWNTREND, STEP_MA, STEP_THEME]


class BoxBreakoutStrategy:
    name = "box_breakout"

    def __init__(self, settings: dict | None = None) -> None:
        cfg = ((settings or {}).get("strategy") or {}).get("box_breakout", {})
        self.ma_windows = tuple(cfg.get("ma_windows", (5, 10, 20)))
        self.cross_window = int(cfg.get("cross_window", 5))
        self.downtrend_lookback = int(cfg.get("downtrend_lookback", 60))
        self.downtrend_min_drop = float(cfg.get("downtrend_min_drop", 0.15))
        self.swing_k = int(cfg.get("swing_k", 3))
        self.neckline_tolerance = float(cfg.get("neckline_tolerance", 0.03))
        self.min_touches = int(cfg.get("min_touches", 2))
        self.box_min_days = int(cfg.get("box_min_days", 30))
        self.box_max_days = int(cfg.get("box_max_days", 60))
        self.min_box_height_pct = float(cfg.get("box_min_height_pct", 0.03))
        self.max_box_height_pct = float(cfg.get("box_max_height_pct", 0.30))
        self.breakout_buffer = float(cfg.get("breakout_buffer", 0.0))
        self.theme_top_n = int(cfg.get("theme_top_n", 5))
        self.theme_consecutive_days = int(cfg.get("theme_consecutive_days", 3))

    def run(
        self,
        *,
        daily_by_code: dict[str, pd.DataFrame],
        rankings: pd.DataFrame,
        members: pd.DataFrame,
        signal_date,
        stock_names: dict[str, str] | None = None,
    ) -> StrategyRunResult:
        signal_ts = pd.Timestamp(signal_date)
        signal_date_str = signal_ts.strftime("%Y-%m-%d")
        stock_names = stock_names or {}
        steps: list[StepSummary] = []
        rejected: list[dict[str, Any]] = []

        prepared = {
            code: self._prepare_daily(df, signal_ts)
            for code, df in daily_by_code.items()
        }

        min_history = max(self.box_min_days + 1, max(self.ma_windows), self.downtrend_lookback)
        current: dict[str, pd.DataFrame] = {}
        failures: Counter[str] = Counter()
        for code, df in prepared.items():
            if len(df) < min_history:
                failures["insufficient_history"] += 1
                rejected.append(self._row(code, stock_names, signal_date_str, [], "insufficient_history", {}))
            else:
                current[code] = df
        steps.append(StepSummary(STEP_HISTORY, len(prepared), len(current), dict(failures)))

        box_results: dict[str, BoxBreakoutResult] = {}
        current, failed = self._filter_box(current, box_results, stock_names, signal_date_str, rejected)
        steps.append(StepSummary(STEP_BOX, steps[-1].passed_count, len(current), failed))

        current, downtrend_evidence, failed = self._filter_downtrend(current, box_results, stock_names, signal_date_str, rejected)
        steps.append(StepSummary(STEP_DOWNTREND, steps[-1].passed_count, len(current), failed))

        current, ma_evidence, failed = self._filter_ma(current, stock_names, signal_date_str, rejected)
        steps.append(StepSummary(STEP_MA, steps[-1].passed_count, len(current), failed))

        theme = add_theme_factor(
            rankings,
            members,
            top_n=self.theme_top_n,
            consecutive_days=self.theme_consecutive_days,
            as_of=signal_ts,
        )
        signals, theme_failed = self._filter_theme(
            current,
            theme,
            box_results,
            downtrend_evidence,
            ma_evidence,
            stock_names,
            signal_date_str,
            rejected,
        )
        steps.append(StepSummary(STEP_THEME, steps[-1].passed_count, len(signals), theme_failed))

        return StrategyRunResult(
            strategy=self.name,
            signal_date=signal_date_str,
            steps=steps,
            signals=signals,
            rejected=rejected,
        )

    @staticmethod
    def _prepare_daily(df: pd.DataFrame, signal_ts: pd.Timestamp) -> pd.DataFrame:
        out = df.copy()
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        out = out[out["date"] <= signal_ts]
        return out.sort_values("date").reset_index(drop=True)

    def _filter_box(
        self,
        current: dict[str, pd.DataFrame],
        box_results: dict[str, BoxBreakoutResult],
        stock_names: dict[str, str],
        signal_date: str,
        rejected: list[dict[str, Any]],
    ) -> tuple[dict[str, pd.DataFrame], dict[str, int]]:
        passed: dict[str, pd.DataFrame] = {}
        failures: Counter[str] = Counter()
        for code, df in current.items():
            result = detect_box_breakout(
                df,
                swing_k=self.swing_k,
                neckline_tolerance=self.neckline_tolerance,
                min_touches=self.min_touches,
                box_min_days=self.box_min_days,
                box_max_days=self.box_max_days,
                breakout_buffer=self.breakout_buffer,
                min_box_height_pct=self.min_box_height_pct,
                max_box_height_pct=self.max_box_height_pct,
            )
            if result.passed:
                box_results[code] = result
                passed[code] = df
            else:
                reason = f"box_{result.reason}"
                failures[reason] += 1
                rejected.append(self._row(code, stock_names, signal_date, [STEP_HISTORY], reason, {}))
        return passed, dict(failures)

    def _filter_downtrend(
        self,
        current: dict[str, pd.DataFrame],
        box_results: dict[str, BoxBreakoutResult],
        stock_names: dict[str, str],
        signal_date: str,
        rejected: list[dict[str, Any]],
    ) -> tuple[dict[str, pd.DataFrame], dict[str, dict[str, float]], dict[str, int]]:
        passed: dict[str, pd.DataFrame] = {}
        evidence: dict[str, dict[str, float]] = {}
        failures: Counter[str] = Counter()
        for code, df in current.items():
            box = box_results[code]
            box_start_pos = len(df) - 1 - int(box.box_days)
            trend_window = df.iloc[: box_start_pos + 1]
            if len(trend_window) < self.downtrend_lookback:
                failures["insufficient_downtrend_history"] += 1
                rejected.append(
                    self._row(
                        code,
                        stock_names,
                        signal_date,
                        [STEP_HISTORY, STEP_BOX],
                        "insufficient_downtrend_history",
                        {},
                    )
                )
                continue
            trend = add_downtrend_factors(
                trend_window,
                lookback=self.downtrend_lookback,
                min_drop=self.downtrend_min_drop,
            )
            last = trend.iloc[-1]
            if bool(last["is_downtrend"]):
                passed[code] = df
                evidence[code] = {"downtrend_drop": float(last["downtrend_drop"])}
            else:
                failures["downtrend_not_met"] += 1
                rejected.append(
                    self._row(code, stock_names, signal_date, [STEP_HISTORY, STEP_BOX], "downtrend_not_met", {})
                )
        return passed, evidence, dict(failures)

    def _filter_ma(
        self,
        current: dict[str, pd.DataFrame],
        stock_names: dict[str, str],
        signal_date: str,
        rejected: list[dict[str, Any]],
    ) -> tuple[dict[str, pd.DataFrame], dict[str, dict[str, Any]], dict[str, int]]:
        passed: dict[str, pd.DataFrame] = {}
        evidence: dict[str, dict[str, Any]] = {}
        failures: Counter[str] = Counter()
        for code, df in current.items():
            ma = add_moving_average_factors(df, windows=self.ma_windows)
            recent = ma.tail(self.cross_window)
            if bool(recent["ma_golden_cross"].any()):
                passed[code] = df
                cross_date = recent[recent["ma_golden_cross"]].iloc[-1]["date"]
                evidence[code] = {"golden_cross_date": pd.Timestamp(cross_date).strftime("%Y-%m-%d")}
            else:
                failures["ma_golden_cross_not_met"] += 1
                rejected.append(
                    self._row(
                        code,
                        stock_names,
                        signal_date,
                        [STEP_HISTORY, STEP_BOX, STEP_DOWNTREND],
                        "ma_golden_cross_not_met",
                        {},
                    )
                )
        return passed, evidence, dict(failures)

    def _filter_theme(
        self,
        current: dict[str, pd.DataFrame],
        theme: ThemeResult,
        box_results: dict[str, BoxBreakoutResult],
        downtrend_evidence: dict[str, dict[str, float]],
        ma_evidence: dict[str, dict[str, Any]],
        stock_names: dict[str, str],
        signal_date: str,
        rejected: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        failures: Counter[str] = Counter()
        signals: list[dict[str, Any]] = []
        concept_map = {
            row["code"]: row["theme_concepts"]
            for _, row in theme.hot_stocks.iterrows()
        }
        for code, df in current.items():
            concepts = concept_map.get(code)
            if concepts:
                evidence = {
                    "box": self._box_evidence(box_results[code]),
                    "downtrend": downtrend_evidence.get(code, {}),
                    "ma": ma_evidence.get(code, {}),
                    "theme_concepts": concepts,
                }
                signals.append(self._row(code, stock_names, signal_date, PASSED_STEPS, None, evidence))
                continue

            if theme.reason == "insufficient_theme_history":
                reason = "insufficient_theme_history"
            elif theme.missing_member_concepts and len(theme.hot_stocks) == 0:
                reason = "theme_members_missing"
            else:
                reason = "not_hot_theme"
            failures[reason] += 1
            rejected.append(
                self._row(
                    code,
                    stock_names,
                    signal_date,
                    [STEP_HISTORY, STEP_BOX, STEP_DOWNTREND, STEP_MA],
                    reason,
                    {},
                )
            )
        return signals, dict(failures)

    def _row(
        self,
        code: str,
        stock_names: dict[str, str],
        signal_date: str,
        passed_steps: list[str],
        failed_reason: str | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "code": str(code),
            "name": stock_names.get(str(code), ""),
            "strategy": self.name,
            "signal_date": signal_date,
            "score": 1.0 if failed_reason is None else 0.0,
            "passed_steps": list(passed_steps),
            "failed_reason": failed_reason,
            "evidence": evidence,
            "chart_path": None,
        }

    @staticmethod
    def _box_evidence(box: BoxBreakoutResult) -> dict[str, Any]:
        return {
            "upper": box.upper,
            "lower": box.lower,
            "upper_touches": box.upper_touches,
            "lower_touches": box.lower_touches,
            "box_days": box.box_days,
        }
