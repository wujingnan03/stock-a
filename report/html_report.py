"""汇总报告：过滤漏斗 + 候选股列表 + 被淘汰原因，每只候选股链接到详情页。

输入是 screen 写出的 run 结果（dict），输出 reports/latest/index.html 与
reports/latest/details/<code>.html。详情图由 report/charts.py 生成。
"""
from __future__ import annotations

import html
from pathlib import Path

import pandas as pd

from report.charts import write_detail_chart

_STEP_LABELS = {
    "history": "历史数据",
    "box_breakout": "箱体突破",
    "downtrend": "下跌趋势",
    "ma_golden_cross": "均线金叉",
    "theme": "热点题材",
}

_REASON_LABELS = {
    "insufficient_history": "历史数据不足",
    "box_no_breakout": "箱体未突破",
    "box_no_valid_box": "未形成有效箱体",
    "downtrend_not_met": "下跌趋势不满足",
    "insufficient_downtrend_history": "下跌趋势历史不足",
    "ma_golden_cross_not_met": "未出现均线金叉",
    "insufficient_theme_history": "热点题材历史不足",
    "not_hot_theme": "未命中热点题材",
    "theme_members_missing": "热点成分缺失",
}


def _step_label(code: str) -> str:
    return _STEP_LABELS.get(str(code), str(code))


def _reason_label(code: str | None) -> str:
    if code in (None, ""):
        return "-"
    return _REASON_LABELS.get(str(code), str(code))


def _funnel_rows(steps: list[dict]) -> str:
    rows = []
    for st in steps:
        reasons = st.get("failed_reasons") or {}
        reason_str = "、".join(f"{html.escape(_reason_label(str(k)))}×{v}" for k, v in reasons.items()) or "-"
        rows.append(
            "<tr>"
            f'<td>{html.escape(_step_label(st.get("name", "")))}</td>'
            f'<td>{st.get("input_count", "")}</td>'
            f'<td style="color:#27ae60">{st.get("passed_count", "")}</td>'
            f'<td style="color:#c0392b">{st.get("failed_count", "")}</td>'
            f"<td>{reason_str}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _box_cell(evidence: dict) -> str:
    box = (evidence or {}).get("box") or {}
    if not box:
        return "-"
    return html.escape(
        f'上颈线 {box.get("upper", "-")} / 下颈线 {box.get("lower", "-")} / '
        f'箱体 {box.get("box_days", "-")} 日'
    )


def _theme_cell(evidence: dict) -> str:
    concepts = (evidence or {}).get("theme_concepts") or []
    return html.escape("/".join(map(str, concepts))) if concepts else "-"


def _signal_reason_cell(signal: dict) -> str:
    evidence = signal.get("evidence") or {}
    parts = []
    passed = signal.get("passed_steps") or []
    if passed:
        parts.append(f"通过步骤 {'、'.join(_step_label(step) for step in passed)}")
    downtrend = evidence.get("downtrend") or {}
    if "downtrend_drop" in downtrend:
        parts.append(f"下跌幅 {downtrend['downtrend_drop']}")
    ma = evidence.get("ma") or {}
    if ma.get("golden_cross_date"):
        parts.append(f"金叉日 {ma['golden_cross_date']}")
    return "<br>".join(html.escape(p) for p in parts) or "-"


def _signal_rows(signals: list[dict], detail_links: dict[str, str]) -> str:
    if not signals:
        return '<tr><td colspan="7" style="color:#888">本次无候选股</td></tr>'
    rows = []
    for sig in signals:
        code = str(sig.get("code", ""))
        ev = sig.get("evidence") or {}
        link = detail_links.get(code)
        code_cell = (
            f'<a href="{html.escape(link)}">{html.escape(code)}</a>' if link else html.escape(code)
        )
        rows.append(
            "<tr>"
            f"<td>{code_cell}</td>"
            f'<td>{html.escape(str(sig.get("name", "") or ""))}</td>'
            f'<td>{html.escape(str(sig.get("signal_date", "")))}</td>'
            f"<td>{_box_cell(ev)}</td>"
            f"<td>{_theme_cell(ev)}</td>"
            f"<td>{_signal_reason_cell(sig)}</td>"
            f'<td>{html.escape(str(sig.get("score", "")))}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _rejected_rows(rejected: list[dict]) -> str:
    if not rejected:
        return '<tr><td colspan="4" style="color:#888">无</td></tr>'
    rows = []
    for r in rejected:
        passed = "、".join(_step_label(step) for step in r.get("passed_steps", [])) or "-"
        rows.append(
            "<tr>"
            f'<td>{html.escape(str(r.get("code", "")))}</td>'
            f'<td>{html.escape(str(r.get("name", "") or ""))}</td>'
            f'<td>{html.escape(_reason_label(r.get("failed_reason")))}</td>'
            f"<td>{html.escape(passed)}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def render_summary_html(run: dict, detail_links: dict[str, str] | None = None) -> str:
    """渲染汇总页 HTML。detail_links: code -> 相对链接。"""
    detail_links = detail_links or {}
    summary = run.get("summary") or {}
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>选股报告 {html.escape(str(run.get("strategy", "")))}</title>
<style>
  body {{ font-family: -apple-system, "PingFang SC", sans-serif; margin: 24px; color: #222; }}
  h1 {{ font-size: 20px; }}
  h2 {{ font-size: 16px; margin-top: 28px; }}
  .meta span {{ display:inline-block; margin-right: 16px; padding: 4px 10px;
                border-radius: 4px; background:#f4f4f4; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 12px; font-size: 13px; }}
  th, td {{ border: 1px solid #ddd; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #fafafa; }}
</style>
</head>
<body>
<h1>选股报告</h1>
<div class="meta">
  <span>策略 {html.escape(str(run.get("strategy", "")))}</span>
  <span>信号日 {html.escape(str(run.get("signal_date", "")))}</span>
  <span>运行 {html.escape(str(run.get("run_id", "")))}</span>
  <span>输入 {summary.get("input", "")}</span>
  <span style="color:#27ae60">入选 {summary.get("selected", "")}</span>
  <span style="color:#c0392b">淘汰 {summary.get("rejected", "")}</span>
</div>

<h2>过滤漏斗</h2>
<table>
<thead><tr><th>步骤</th><th>输入</th><th>通过</th><th>淘汰</th><th>失败原因</th></tr></thead>
<tbody>
{_funnel_rows(run.get("steps") or [])}
</tbody>
</table>

<h2>候选股</h2>
<table>
<thead><tr><th>代码</th><th>名称</th><th>信号日</th><th>箱体/颈线</th><th>热点概念</th><th>入选依据</th><th>评分</th></tr></thead>
<tbody>
{_signal_rows(run.get("signals") or [], detail_links)}
</tbody>
</table>

<h2>被淘汰股票</h2>
<table>
<thead><tr><th>代码</th><th>名称</th><th>失败原因</th><th>已通过步骤</th></tr></thead>
<tbody>
{_rejected_rows(run.get("rejected") or [])}
</tbody>
</table>
</body>
</html>"""


def _has_signal_date(daily, signal: dict) -> bool:
    signal_date = pd.to_datetime(signal.get("signal_date"), errors="coerce")
    if pd.isna(signal_date):
        return False
    dates = pd.to_datetime(daily["date"], errors="coerce").dt.normalize()
    return bool((dates == signal_date.normalize()).any())


def write_report(
    run: dict,
    out_dir: str | Path,
    *,
    store=None,
    ma_windows: tuple[int, int, int] = (5, 10, 20),
) -> dict:
    """生成汇总页与各候选股详情页。

    返回 {"index": Path, "details": {code: Path}}。
    本地没有日线的候选股只列在汇总页，不生成详情页（链接缺省）。
    """
    out_dir = Path(out_dir)
    details_dir = out_dir / "details"
    if details_dir.exists():
        for old_html in details_dir.glob("*.html"):
            old_html.unlink()

    detail_paths: dict[str, Path] = {}
    detail_links: dict[str, str] = {}
    for sig in run.get("signals") or []:
        code = str(sig.get("code", ""))
        if not code or store is None:
            continue
        daily = store.read_daily(code)
        if daily is None or daily.empty:
            continue
        if not _has_signal_date(daily, sig):
            continue
        path = write_detail_chart(
            daily, sig, details_dir / f"{code}.html", ma_windows=ma_windows
        )
        detail_paths[code] = path
        detail_links[code] = f"details/{code}.html"

    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.html"
    index_path.write_text(render_summary_html(run, detail_links), encoding="utf-8")

    return {"index": index_path, "details": detail_paths}
