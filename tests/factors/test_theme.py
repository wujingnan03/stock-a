from __future__ import annotations

import pandas as pd

from factors.theme import add_theme_factor

D1, D2, D3, D4 = "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"


def _rankings(rows: list[tuple[str, str, int]], *, with_rank: bool = True) -> pd.DataFrame:
    """rows = [(date, concept_code, rank), ...]，pct_change 由 rank 反推（rank 越小涨幅越大）。"""
    data = {
        "date": pd.to_datetime([r[0] for r in rows]),
        "concept_code": [r[1] for r in rows],
        "concept_name": [f"概念{r[1]}" for r in rows],
        "pct_change": [10.0 - r[2] for r in rows],
    }
    if with_rank:
        data["rank"] = [r[2] for r in rows]
    return pd.DataFrame(data)


def _members(pairs: list[tuple[str, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "concept_code": [p[0] for p in pairs],
            "code": [p[1] for p in pairs],
            "name": [f"股{p[1]}" for p in pairs],
        }
    )


def test_consecutive_three_days_top5_is_hot():
    rankings = _rankings([
        (D1, "A", 1), (D1, "B", 8),
        (D2, "A", 2), (D2, "B", 8),
        (D3, "A", 1), (D3, "B", 1),  # B 仅最后一天进前5
    ])
    members = _members([("A", "000001"), ("A", "000002"), ("B", "000003")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert res.reason == "ok"
    assert res.hot_concepts == ["A"]
    assert set(res.hot_stocks["code"]) == {"000001", "000002"}
    assert res.missing_member_concepts == []


def test_non_consecutive_top5_is_not_hot():
    rankings = _rankings([
        (D1, "A", 1),
        (D2, "A", 8),  # 中间掉出前5
        (D3, "A", 1),
    ])
    members = _members([("A", "000001")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert res.reason == "no_hot_concept"
    assert res.hot_concepts == []
    assert res.hot_stocks.empty


def test_only_two_days_history_is_insufficient():
    rankings = _rankings([
        (D2, "A", 1),
        (D3, "A", 1),
    ])
    members = _members([("A", "000001")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert res.reason == "insufficient_theme_history"
    assert res.hot_concepts == []
    assert res.hot_stocks.empty


def test_hot_concept_missing_members_is_degraded():
    rankings = _rankings([
        (D1, "A", 1),
        (D2, "A", 1),
        (D3, "A", 1),
    ])
    members = _members([])  # 没有 A 的成分映射

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert res.hot_concepts == ["A"]
    assert res.missing_member_concepts == ["A"]
    assert res.hot_stocks.empty


def test_stock_in_multiple_hot_concepts_lists_all():
    rankings = _rankings([
        (D1, "A", 1), (D1, "B", 2),
        (D2, "A", 1), (D2, "B", 2),
        (D3, "A", 1), (D3, "B", 2),
    ])
    members = _members([("A", "000001"), ("B", "000001")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert set(res.hot_concepts) == {"A", "B"}
    row = res.hot_stocks[res.hot_stocks["code"] == "000001"].iloc[0]
    assert set(row["theme_concepts"]) == {"A", "B"}


def test_as_of_limits_window_to_ending_date():
    # 4 天数据：A 在 D1 掉榜，D2-D4 连续在榜。as_of 不同会取到不同窗口，结果应不同。
    rankings = _rankings([
        (D1, "A", 9),  # 第一天掉出前5
        (D2, "A", 1),
        (D3, "A", 1),
        (D4, "A", 1),
    ])
    members = _members([("A", "000001")])

    # as_of=D3 → 窗口[D1,D2,D3]，A 在 D1 不在前5 → 非热点
    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3, as_of=D3)
    assert res.reason == "no_hot_concept"
    assert pd.Timestamp(res.as_of) == pd.Timestamp(D3)

    # 不传 as_of → 窗口[D2,D3,D4]，A 连续三天 → 热点
    res2 = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)
    assert res2.reason == "ok"
    assert pd.Timestamp(res2.as_of) == pd.Timestamp(D4)


def test_hot_concept_absent_from_nonempty_members_is_degraded():
    rankings = _rankings([
        (D1, "A", 1),
        (D2, "A", 1),
        (D3, "A", 1),
    ])
    members = _members([("OTHER", "000009")])  # 成分表非空，但没有热点概念 A

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert res.hot_concepts == ["A"]
    assert res.missing_member_concepts == ["A"]
    assert res.hot_stocks.empty


def test_top_n_derived_from_pct_change_when_no_rank_column():
    # 每天放 6 个概念：A,C,D,E,F 居前5，B 第6，仅靠 pct_change 排序应把 B 排除。
    fillers = [("C", 2), ("D", 3), ("E", 4), ("F", 5)]
    rows = []
    for d in (D1, D2, D3):
        rows.append((d, "A", 1))
        rows.append((d, "B", 6))
        rows.extend((d, c, r) for c, r in fillers)
    rankings = _rankings(rows, with_rank=False)
    members = _members([("A", "000001"), ("B", "000002")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert "A" in res.hot_concepts
    assert "B" not in res.hot_concepts  # B 的名次始终在5名外


def test_rank_decision_is_per_day_not_whole_window():
    # D1/D2 有 rank（B 第6名，按名次应排除）；D3 rank 缺失需按 pct_change 回退。
    # 若错误地整窗回退 pct_change，B（pct_change 最高）会被误判为连续热点。
    concepts = [("A", 9.0, 1), ("C", 8.0, 2), ("D", 7.0, 3), ("E", 6.0, 4), ("F", 5.0, 5), ("B", 99.0, 6)]
    rows = []
    for d in (D1, D2):
        for code, pct, rank in concepts:
            rows.append((d, code, pct, rank))
    for code, pct, rank in concepts:
        rows.append((D3, code, pct, None))  # 最后一天无 rank
    rankings = pd.DataFrame(
        {
            "date": pd.to_datetime([r[0] for r in rows]),
            "concept_code": [r[1] for r in rows],
            "concept_name": [f"概念{r[1]}" for r in rows],
            "pct_change": [r[2] for r in rows],
            "rank": [r[3] for r in rows],
        }
    )
    members = _members([("A", "000001"), ("B", "000002")])

    res = add_theme_factor(rankings, members, top_n=5, consecutive_days=3)

    assert "B" not in res.hot_concepts  # 按天判定：D1/D2 用 rank 已把 B 排除
    assert "A" in res.hot_concepts


def test_empty_rankings_is_insufficient():
    res = add_theme_factor(_rankings([]), _members([]), top_n=5, consecutive_days=3)

    assert res.reason == "insufficient_theme_history"
    assert res.as_of is None
    assert res.hot_stocks.empty


def test_invalid_params_raise():
    rankings = _rankings([(D1, "A", 1)])
    for bad in (dict(top_n=0), dict(consecutive_days=0)):
        try:
            add_theme_factor(rankings, _members([]), **{"top_n": 5, "consecutive_days": 3, **bad})
        except ValueError:
            pass
        else:
            raise AssertionError(f"非法参数应抛出 ValueError: {bad}")
