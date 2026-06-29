from __future__ import annotations

import json

import pandas as pd
import pytest

from data.store import ParquetStore
import main as cli
from report.charts import build_detail_figure, detail_chart_html
from report.html_report import render_summary_html, write_report


def _run() -> dict:
    return {
        "status": "ok",
        "run_id": "box_breakout_20240113_20260101000000",
        "strategy": "box_breakout",
        "signal_date": "2024-01-13",
        "steps": [
            {"name": "history", "input_count": 6, "passed_count": 5, "failed_count": 1, "failed_reasons": {"insufficient_history": 1}},
            {"name": "box_breakout", "input_count": 5, "passed_count": 4, "failed_count": 1, "failed_reasons": {"box_no_valid_box": 1}},
            {"name": "downtrend", "input_count": 4, "passed_count": 3, "failed_count": 1, "failed_reasons": {"downtrend_not_met": 1}},
            {"name": "ma_golden_cross", "input_count": 3, "passed_count": 2, "failed_count": 1, "failed_reasons": {"ma_golden_cross_not_met": 1}},
            {"name": "theme", "input_count": 2, "passed_count": 1, "failed_count": 1, "failed_reasons": {"not_hot_theme": 1}},
        ],
        "signals": [
            {
                "code": "000001",
                "name": "平安银行",
                "strategy": "box_breakout",
                "signal_date": "2024-01-13",
                "score": 1.0,
                "passed_steps": ["history", "box_breakout", "downtrend", "ma_golden_cross", "theme"],
                "failed_reason": None,
                "evidence": {
                    "box": {"upper": 11.0, "lower": 10.0, "upper_touches": 2, "lower_touches": 2, "box_days": 6},
                    "downtrend": {"downtrend_drop": 0.22},
                    "ma": {"golden_cross_date": "2024-01-13"},
                    "theme_concepts": ["A"],
                },
                "chart_path": None,
            }
        ],
        "rejected": [
            {
                "code": "000006",
                "name": "深振业A",
                "strategy": "box_breakout",
                "signal_date": "2024-01-13",
                "score": 0.0,
                "passed_steps": ["history", "box_breakout", "downtrend", "ma_golden_cross"],
                "failed_reason": "not_hot_theme",
                "evidence": {},
                "chart_path": None,
            }
        ],
        "summary": {"input": 6, "selected": 1, "rejected": 5},
    }


def _daily(code: str = "000001") -> pd.DataFrame:
    closes = [20.0, 18.0, 16.0, 14.0, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 10.9, 10.1, 13.0]
    highs = [c + 0.2 for c in closes]
    lows = [c - 0.2 for c in closes]
    for i, c in enumerate(closes):
        if c == 10.9:
            highs[i], lows[i] = 11.0, 10.5
        elif c == 10.1:
            highs[i], lows[i] = 10.5, 10.0
        elif c == 13.0:
            highs[i], lows[i] = 13.1, 12.7
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=len(closes), freq="D"),
            "code": code,
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": 1000,
        }
    )


def test_summary_html_has_funnel_candidates_and_reasons():
    html = render_summary_html(_run())

    assert "箱体突破" in html
    assert "2024-01-13" in html
    # 过滤漏斗各步骤名与计数
    for step in ("历史数据", "箱体突破", "下跌趋势", "均线金叉", "热点题材"):
        assert step in html
    # 候选股与被淘汰原因都能追溯
    assert "000001" in html
    assert "平安银行" in html
    assert "000006" in html
    assert "未命中热点题材" in html


def test_summary_html_explains_why_signal_passed():
    html = render_summary_html(_run())

    assert "通过步骤" in html
    assert "历史数据、箱体突破、下跌趋势、均线金叉、热点题材" in html
    assert "下跌幅 0.22" in html
    assert "金叉日 2024-01-13" in html


def test_summary_html_keeps_unknown_codes_as_fallback():
    run = _run()
    run["steps"].append(
        {"name": "custom_step", "input_count": 1, "passed_count": 0, "failed_count": 1, "failed_reasons": {"custom_reason": 1}}
    )
    run["rejected"].append(
        {
            "code": "999999",
            "name": "",
            "strategy": "box_breakout",
            "signal_date": "2024-01-13",
            "score": 0.0,
            "passed_steps": ["custom_step"],
            "failed_reason": "custom_reason",
            "evidence": {},
            "chart_path": None,
        }
    )

    html = render_summary_html(run)

    assert "custom_step" in html
    assert "custom_reason×1" in html


def test_detail_figure_marks_necklines_and_breakout():
    signal = _run()["signals"][0]
    fig = build_detail_figure(_daily(), signal, ma_windows=(2, 3, 4))

    annotations = "".join(str(a.text) for a in fig.layout.annotations)
    assert "上颈线 11.0" in annotations
    assert "下颈线 10.0" in annotations
    assert "突破日" in annotations
    # 至少有 K 线 + 三条均线
    trace_names = [t.name for t in fig.data if t.name]
    assert any("ma2" == n for n in trace_names)
    assert any("ma4" == n for n in trace_names)


def test_detail_chart_html_contains_code_and_plotly():
    signal = _run()["signals"][0]
    html = detail_chart_html(_daily(), signal, ma_windows=(2, 3, 4))

    assert "000001" in html
    assert "plotly" in html.lower()


def test_write_report_creates_index_and_detail(tmp_path):
    store = ParquetStore(root=tmp_path, paths={"raw_daily": "raw/daily"})
    store.write_daily(_daily("000001"))

    out_dir = tmp_path / "reports"
    result = write_report(_run(), out_dir, store=store, ma_windows=(2, 3, 4))

    index_path = out_dir / "index.html"
    assert index_path.exists()
    assert result["index"] == index_path
    detail_path = out_dir / "details" / "000001.html"
    assert detail_path.exists()
    assert result["details"]["000001"] == detail_path
    # 汇总页链接到详情页
    assert "details/000001.html" in index_path.read_text(encoding="utf-8")


def test_write_report_without_daily_lists_candidate_without_detail(tmp_path):
    store = ParquetStore(root=tmp_path, paths={"raw_daily": "raw/daily"})  # 无日线

    out_dir = tmp_path / "reports"
    result = write_report(_run(), out_dir, store=store, ma_windows=(2, 3, 4))

    assert (out_dir / "index.html").exists()
    assert result["details"] == {}
    # 候选股仍在汇总页，但无详情链接文件
    assert not (out_dir / "details" / "000001.html").exists()
    assert "000001" in (out_dir / "index.html").read_text(encoding="utf-8")


def test_write_report_removes_stale_detail_files(tmp_path):
    store = ParquetStore(root=tmp_path, paths={"raw_daily": "raw/daily"})  # 当前候选无日线
    out_dir = tmp_path / "reports"
    stale = out_dir / "details" / "000001.html"
    stale.parent.mkdir(parents=True)
    stale.write_text("old report", encoding="utf-8")

    result = write_report(_run(), out_dir, store=store, ma_windows=(2, 3, 4))

    assert result["details"] == {}
    assert not stale.exists()


def test_write_report_skips_detail_when_signal_date_missing_from_daily(tmp_path):
    store = ParquetStore(root=tmp_path, paths={"raw_daily": "raw/daily"})
    stale_daily = _daily("000001")
    stale_daily = stale_daily[stale_daily["date"] < pd.Timestamp("2024-01-13")]
    store.write_daily(stale_daily)

    result = write_report(_run(), tmp_path / "reports", store=store, ma_windows=(2, 3, 4))

    assert result["details"] == {}
    assert not (tmp_path / "reports" / "details" / "000001.html").exists()


def test_write_report_empty_signals_still_renders_funnel(tmp_path):
    run = _run()
    run["signals"] = []
    run["summary"]["selected"] = 0
    store = ParquetStore(root=tmp_path, paths={"raw_daily": "raw/daily"})

    out_dir = tmp_path / "reports"
    write_report(run, out_dir, store=store)

    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "历史数据" in html  # 漏斗仍在


def test_store_rejects_unsafe_run_id(tmp_path):
    store = ParquetStore(root=tmp_path)

    for run_id in ("../secrets", "/tmp/outside", "bad/name", ""):
        with pytest.raises(ValueError, match="非法 run_id"):
            store.run_result_path(run_id)


def test_report_cli_outputs_contract_for_explicit_and_latest_run(tmp_path, monkeypatch, capsys):
    paths = {
        "raw_daily": str(tmp_path / "raw" / "daily"),
        "concept_rankings": str(tmp_path / "concepts"),
        "snapshot": str(tmp_path / "snapshot.json"),
        "runs": str(tmp_path / "runs"),
        "reports": str(tmp_path / "reports"),
    }
    monkeypatch.setattr(
        "config_loader.load_settings",
        lambda: {"paths": paths, "strategy": {"box_breakout": {"ma_windows": [2, 3, 4]}}},
    )
    store = ParquetStore(paths=paths)
    store.write_daily(_daily("000001"))
    store.write_run_result("box_breakout_20240113_20260101000000", _run())

    assert cli.main(["report", "--run-id", "box_breakout_20240113_20260101000000"]) == 0
    explicit = json.loads(capsys.readouterr().out)
    assert explicit["status"] == "ok"
    assert explicit["index"].endswith("index.html")
    assert explicit["detail_count"] == 1
    assert "000001" in explicit["details"]

    assert cli.main(["report"]) == 0
    latest = json.loads(capsys.readouterr().out)
    assert latest["run_id"] == "box_breakout_20240113_20260101000000"


def test_report_cli_missing_run_returns_invalid_input(tmp_path, monkeypatch, capsys):
    paths = {
        "raw_daily": str(tmp_path / "raw" / "daily"),
        "concept_rankings": str(tmp_path / "concepts"),
        "snapshot": str(tmp_path / "snapshot.json"),
        "runs": str(tmp_path / "runs"),
        "reports": str(tmp_path / "reports"),
    }
    monkeypatch.setattr("config_loader.load_settings", lambda: {"paths": paths})

    assert cli.main(["report", "--run-id", "missing_run"]) == 30
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "invalid_input"
