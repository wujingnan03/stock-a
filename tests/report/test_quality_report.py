"""report/quality_report.py 单元测试。"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from data.quality import evaluate_daily
from report.quality_report import (
    build_quality_report,
    render_quality_report_html,
    write_quality_report_html,
    write_quality_report_json,
)


def _daily(n: int, code: str) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=n)
    base = np.linspace(10.0, 12.0, n)
    return pd.DataFrame(
        {
            "date": dates, "code": code,
            "open": base, "high": base + 0.1, "low": base - 0.1, "close": base,
            "volume": np.full(n, 1e6), "amount": np.full(n, 1e7), "turnover": np.nan,
            "source": "tushare", "adjust": "qfq", "fetched_at": pd.Timestamp("2024-06-01"),
        }
    )


def _results():
    good = evaluate_daily(_daily(100, "000001.SZ"))
    short_df = _daily(20, "300750.SZ")
    short_df.loc[0, "volume"] = 0.0
    short = evaluate_daily(short_df)  # skip + warn
    bad = _daily(100, "600000.SH")
    bad.loc[5, "high"] = 1.0
    bad.loc[5, "low"] = 9.0
    blocked = evaluate_daily(bad)  # block
    return [good, short, blocked]


def test_build_summary_counts():
    report = build_quality_report(_results(), source="tushare")
    s = report["summary"]
    assert s["total"] == 3
    assert s["blocked"] == 1
    assert s["skipped"] == 1
    assert "600000.SH" in s["block_codes"]
    assert "300750.SZ" in s["skip_codes"]
    assert "300750.SZ" in s["warn_codes"]
    assert len(report["stocks"]) == 3


def test_passed_excludes_blocked():
    report = build_quality_report(_results())
    # skip 不算阻断，仍计入 passed
    assert report["summary"]["passed"] == 2


def test_report_includes_agent_decision_fields():
    report = build_quality_report(
        _results(),
        source="tushare",
        quality_cfg={"max_daily_change": 0.1, "min_history_days": 80},
    )
    by_code = {s["code"]: s for s in report["stocks"]}
    assert report["schema_version"] == 1
    assert report["thresholds"]["max_daily_change"] == 0.1
    assert by_code["000001.SZ"]["decision"] == "pass"
    assert by_code["300750.SZ"]["decision"] == "skip"
    assert by_code["600000.SH"]["decision"] == "block"
    assert by_code["300750.SZ"]["can_store"]
    assert not by_code["300750.SZ"]["can_trade"]


def test_write_json(tmp_path):
    report = build_quality_report(_results(), source="tushare")
    path = write_quality_report_json(report, tmp_path / "q" / "quality_report.json")
    assert path.exists()
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["summary"]["total"] == 3


def test_render_html_contains_keywords():
    report = build_quality_report(_results(), source="tushare")
    html = render_quality_report_html(report)
    assert "数据质检报告" in html
    assert "600000.SH" in html
    assert "HIGH_LT_LOW" in html


def test_write_html(tmp_path):
    report = build_quality_report(_results())
    path = write_quality_report_html(report, tmp_path / "quality_report.html")
    assert path.exists()
    assert "<table" in path.read_text(encoding="utf-8")


def test_empty_results():
    report = build_quality_report([])
    assert report["summary"]["total"] == 0
    assert render_quality_report_html(report)  # 不抛异常
