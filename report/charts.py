"""个股详情图：Plotly K 线 + 均线 + 上/下颈线 + 箱体区间 + 突破日标记。

图表用于人工复核箱体识别质量，因此把策略证据（颈线、箱体周期、突破日）直接画在
K 线上，并用悬停查看价格与日期。这里只负责画图，数据读取由 html_report 完成。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go


def _prepare(daily: pd.DataFrame, signal: dict) -> pd.DataFrame:
    """按信号日截断、排序、补 MA 列。"""
    df = daily.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.sort_values("date").reset_index(drop=True)
    signal_date = pd.to_datetime(signal.get("signal_date"))
    if signal_date is not None and not pd.isna(signal_date):
        df = df[df["date"] <= signal_date].reset_index(drop=True)
    return df


def build_detail_figure(
    daily: pd.DataFrame,
    signal: dict,
    *,
    ma_windows: tuple[int, int, int] = (5, 10, 20),
) -> go.Figure:
    """构造单只候选股的详情图。

    画出：K 线、三条均线、上下颈线（带数值标注）、箱体区间阴影、突破日竖线。
    """
    df = _prepare(daily, signal)
    code = str(signal.get("code", ""))

    fig = go.Figure()
    if df.empty:
        fig.update_layout(title=f"{code} 无可用日线")
        return fig

    fig.add_trace(
        go.Candlestick(
            x=df["date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name=code,
            increasing_line_color="#c0392b",
            decreasing_line_color="#27ae60",
        )
    )

    # 均线：与 F1 一致用简单移动平均（窗口不足返回 NaN），但解耦金叉逻辑以支持任意窗口数
    close = pd.to_numeric(df["close"], errors="coerce")
    for w in ma_windows:
        ma = close.rolling(int(w), min_periods=int(w)).mean()
        fig.add_trace(
            go.Scatter(
                x=df["date"],
                y=ma,
                mode="lines",
                name=f"ma{w}",
                line=dict(width=1),
            )
        )

    box = (signal.get("evidence") or {}).get("box") or {}
    upper = box.get("upper")
    lower = box.get("lower")
    box_days = box.get("box_days")

    x0 = df["date"].iloc[0]
    x1 = df["date"].iloc[-1]

    # 箱体区间阴影：从突破日前 box_days 根到突破日前一根
    if box_days:
        n = int(box_days)
        breakout_pos = len(df) - 1
        start_pos = max(0, breakout_pos - n)
        end_pos = max(start_pos, breakout_pos - 1)
        if upper is not None and lower is not None:
            fig.add_shape(
                type="rect",
                x0=df["date"].iloc[start_pos],
                x1=df["date"].iloc[end_pos],
                y0=float(lower),
                y1=float(upper),
                fillcolor="rgba(52,152,219,0.12)",
                line=dict(width=0),
                layer="below",
            )

    # 上下颈线 + 数值标注
    if upper is not None:
        fig.add_hline(
            y=float(upper),
            line=dict(color="#e67e22", dash="dash", width=1),
            annotation_text=f"上颈线 {float(upper)}",
            annotation_position="top left",
        )
    if lower is not None:
        fig.add_hline(
            y=float(lower),
            line=dict(color="#2980b9", dash="dash", width=1),
            annotation_text=f"下颈线 {float(lower)}",
            annotation_position="bottom left",
        )

    # 突破日竖线
    signal_date = pd.to_datetime(signal.get("signal_date"))
    if signal_date is not None and not pd.isna(signal_date):
        fig.add_vline(
            x=signal_date,
            line=dict(color="#8e44ad", width=1),
            annotation_text="突破日",
            annotation_position="top right",
        )

    concepts = (signal.get("evidence") or {}).get("theme_concepts") or []
    name = str(signal.get("name", "") or "")
    title = f"{code} {name}".strip()
    if concepts:
        title += f"　热点：{'/'.join(map(str, concepts))}"

    fig.update_layout(
        title=title,
        xaxis_rangeslider_visible=False,
        xaxis_range=[x0, x1],
        height=600,
        margin=dict(l=40, r=20, t=50, b=30),
        legend=dict(orientation="h"),
    )
    return fig


def detail_chart_html(
    daily: pd.DataFrame,
    signal: dict,
    *,
    ma_windows: tuple[int, int, int] = (5, 10, 20),
    include_plotlyjs: str = "cdn",
) -> str:
    """生成单只候选股详情页 HTML 字符串。"""
    fig = build_detail_figure(daily, signal, ma_windows=ma_windows)
    return fig.to_html(full_html=True, include_plotlyjs=include_plotlyjs)


def write_detail_chart(
    daily: pd.DataFrame,
    signal: dict,
    path: str | Path,
    *,
    ma_windows: tuple[int, int, int] = (5, 10, 20),
    include_plotlyjs: str = "cdn",
) -> Path:
    """把详情页写入磁盘。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        detail_chart_html(daily, signal, ma_windows=ma_windows, include_plotlyjs=include_plotlyjs),
        encoding="utf-8",
    )
    return path
