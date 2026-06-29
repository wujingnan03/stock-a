"""质检报告生成：把若干 QualityResult 汇总为机器可读 JSON 与人可读 HTML。

- quality_report.json：给其他 Agent 判断本次数据是否可用（summary + 每股 issues）。
- quality_report.html：给人看的表格，展示阻断/告警/跳过与跳过清单。
"""
from __future__ import annotations

import html
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from data.quality import (
    DEFAULT_MAX_DAILY_CHANGE,
    DEFAULT_MIN_HISTORY_DAYS,
    LEVEL_BLOCK,
    LEVEL_SKIP,
    LEVEL_WARN,
    QualityResult,
)


def _decision(result: QualityResult) -> str:
    if result.blocked:
        return "block"
    if result.skipped:
        return "skip"
    if any(i.level == LEVEL_WARN for i in result.issues):
        return "pass_with_warnings"
    return "pass"


def build_quality_report(
    results: list[QualityResult],
    *,
    source: str = "",
    fetched_at: str | None = None,
    quality_cfg: dict | None = None,
) -> dict:
    """汇总质检结论为字典（可直接序列化）。"""
    cfg = quality_cfg or {}
    thresholds = {
        "max_daily_change": float(cfg.get("max_daily_change", DEFAULT_MAX_DAILY_CHANGE)),
        "min_history_days": int(cfg.get("min_history_days", DEFAULT_MIN_HISTORY_DAYS)),
    }
    blocked = [r for r in results if r.blocked]
    skipped = [r for r in results if r.skipped and not r.blocked]
    warned = [r for r in results if any(i.level == LEVEL_WARN for i in r.issues)]
    passed = [r for r in results if r.passed]

    stocks = []
    for r in results:
        stocks.append(
            {
                "code": r.code,
                "blocked": r.blocked,
                "skipped": r.skipped,
                "passed": r.passed,
                "decision": _decision(r),
                "can_store": not r.blocked,
                "can_trade": not r.blocked and not r.skipped,
                "issues": [asdict(i) for i in r.issues],
                "stats": r.stats,
            }
        )

    return {
        "schema_version": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "fetched_at": fetched_at,
        "thresholds": thresholds,
        "summary": {
            "total": len(results),
            "passed": len(passed),
            "blocked": len(blocked),
            "skipped": len(skipped),
            "warned": len(warned),
            "block_codes": [r.code for r in blocked],
            "skip_codes": [r.code for r in skipped],
            "warn_codes": [r.code for r in warned],
        },
        "stocks": stocks,
    }


def write_quality_report_json(report: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


_LEVEL_LABEL = {LEVEL_BLOCK: "阻断", LEVEL_WARN: "告警", LEVEL_SKIP: "跳过"}
_LEVEL_COLOR = {LEVEL_BLOCK: "#c0392b", LEVEL_WARN: "#e67e22", LEVEL_SKIP: "#7f8c8d"}


def _issue_badges(issues: list[dict]) -> str:
    if not issues:
        return '<span style="color:#27ae60">OK</span>'
    parts = []
    for i in issues:
        color = _LEVEL_COLOR.get(i["level"], "#333")
        label = _LEVEL_LABEL.get(i["level"], i["level"])
        msg = html.escape(f"[{label}] {i['rule']}: {i['message']}")
        parts.append(f'<div style="color:{color}">{msg}</div>')
    return "".join(parts)


def render_quality_report_html(report: dict) -> str:
    s = report["summary"]
    rows = []
    for st in report["stocks"]:
        stats = st.get("stats", {})
        period = f'{stats.get("start", "")} ~ {stats.get("end", "")}'
        rows.append(
            "<tr>"
            f'<td>{html.escape(str(st["code"]))}</td>'
            f'<td>{stats.get("rows", "")}</td>'
            f"<td>{html.escape(period)}</td>"
            f'<td>{"是" if st["blocked"] else ""}</td>'
            f'<td>{"是" if st["skipped"] else ""}</td>'
            f'<td>{_issue_badges(st["issues"])}</td>'
            "</tr>"
        )
    rows_html = "\n".join(rows)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>数据质检报告</title>
<style>
  body {{ font-family: -apple-system, "PingFang SC", sans-serif; margin: 24px; color: #222; }}
  h1 {{ font-size: 20px; }}
  .summary span {{ display:inline-block; margin-right: 16px; padding: 4px 10px;
                   border-radius: 4px; background:#f4f4f4; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 16px; font-size: 13px; }}
  th, td {{ border: 1px solid #ddd; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #fafafa; }}
</style>
</head>
<body>
<h1>数据质检报告</h1>
<p>生成时间：{html.escape(report.get("generated_at", ""))}　
   数据源：{html.escape(report.get("source", "") or "-")}</p>
<div class="summary">
  <span>总数 {s["total"]}</span>
  <span style="color:#27ae60">通过 {s["passed"]}</span>
  <span style="color:#c0392b">阻断 {s["blocked"]}</span>
  <span style="color:#7f8c8d">跳过 {s["skipped"]}</span>
  <span style="color:#e67e22">含告警 {s["warned"]}</span>
</div>
<table>
<thead>
<tr><th>代码</th><th>行数</th><th>区间</th><th>阻断</th><th>跳过</th><th>问题明细</th></tr>
</thead>
<tbody>
{rows_html}
</tbody>
</table>
</body>
</html>"""


def write_quality_report_html(report: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_quality_report_html(report), encoding="utf-8")
    return path
