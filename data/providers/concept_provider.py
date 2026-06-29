"""Tushare 概念题材数据源（同花顺 ths_*）。

接口对应（10000 积分实测可用，见 scripts/probe_tushare.py）：
- get_concept_list    -> pro.ths_index(exchange="A", type="N")
- get_concept_ranking -> pro.ths_daily(trade_date=...)，用概念列表过滤后按 pct_change 排名
- get_concept_members -> pro.ths_member(ts_code=concept_code)

字段口径（实测）：
- ths_index: ts_code(概念码,如 885810.TI), name, count, exchange, list_date, type
- ths_daily: ts_code, trade_date, ..., pct_change(已是百分比), ...
- ths_member: ts_code(概念码), con_code(如 000001.SZ), con_name

concept_code 保留 Tushare 原始写法（如 885810.TI），不归一化；成分股 code 归一化为 6 位。
所有网络调用经 throttle + with_retry，控制频次、规避限频。
"""
from __future__ import annotations

import pandas as pd

from data.providers.base import ConceptDataProvider, ProviderError
from data.providers.throttle import Throttle, with_retry
from data.providers.tushare_provider import _ymd, resolve_token
from data.symbols import normalize_code

CONCEPT_LIST_COLUMNS = ["concept_code", "concept_name", "count"]
CONCEPT_RANKING_COLUMNS = ["date", "concept_code", "concept_name", "pct_change", "rank"]
CONCEPT_MEMBER_COLUMNS = ["concept_code", "code", "name"]


class TushareConceptProvider(ConceptDataProvider):
    """Tushare 概念 provider。

    构造参数：
    - settings: 全局配置 dict（token 只读 data.tushare_token；另读 request_sleep / max_retries）。
    - pro: 仅用于测试注入；为 None 时用真实 tushare 客户端。
    """

    def __init__(self, settings: dict | None = None, *, pro=None) -> None:
        settings = settings or {}
        dcfg = settings.get("data", {}) if isinstance(settings, dict) else {}
        self._throttle = Throttle(dcfg.get("request_sleep", 0.3))
        self._max_retries = int(dcfg.get("max_retries", 3))
        self._concept_list_cache: pd.DataFrame | None = None
        if pro is not None:
            self._pro = pro
        else:
            import tushare as ts  # 延迟导入
            self._pro = ts.pro_api(resolve_token(dcfg))

    @property
    def name(self) -> str:
        return "tushare"

    def get_concept_list(self) -> pd.DataFrame:
        if self._concept_list_cache is not None:
            return self._concept_list_cache.copy()
        raw = with_retry(
            lambda: self._pro.ths_index(exchange="A", type="N"),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({c: pd.Series(dtype="object") for c in CONCEPT_LIST_COLUMNS})
        out = pd.DataFrame({
            "concept_code": raw["ts_code"].astype("object"),
            "concept_name": raw["name"].astype("object"),
            "count": pd.to_numeric(raw.get("count"), errors="coerce"),
        })
        self._concept_list_cache = out.reset_index(drop=True)
        return self._concept_list_cache.copy()

    def get_concept_ranking(self, trade_date: str, top_n: int | None = None) -> pd.DataFrame:
        raw = with_retry(
            lambda: self._pro.ths_daily(trade_date=_ymd(trade_date)),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        empty = pd.DataFrame({
            "date": pd.Series(dtype="datetime64[ns]"),
            "concept_code": pd.Series(dtype="object"),
            "concept_name": pd.Series(dtype="object"),
            "pct_change": pd.Series(dtype="float64"),
            "rank": pd.Series(dtype="int64"),
        })
        if raw is None or len(raw) == 0:
            return empty

        # 只保留概念列表（type=N）内的指数，过滤掉行业/地域等其它指数
        concepts = self.get_concept_list()
        name_map = dict(zip(concepts["concept_code"], concepts["concept_name"]))
        df = raw[raw["ts_code"].isin(name_map.keys())].copy()
        if len(df) == 0:
            return empty

        df = pd.DataFrame({
            "date": pd.to_datetime(df["trade_date"], format="%Y%m%d"),
            "concept_code": df["ts_code"].astype("object"),
            "concept_name": df["ts_code"].map(name_map).astype("object"),
            "pct_change": pd.to_numeric(df["pct_change"], errors="coerce"),
        })
        df = df.sort_values("pct_change", ascending=False).reset_index(drop=True)
        df["rank"] = df.index + 1
        if top_n is not None:
            try:
                n = int(top_n)
            except (TypeError, ValueError) as exc:
                raise ProviderError("top_n 必须是正整数") from exc
            if n < 1:
                raise ProviderError("top_n 必须是正整数")
            df = df.head(n).reset_index(drop=True)
        return df[CONCEPT_RANKING_COLUMNS]

    def get_concept_members(self, concept_code: str) -> pd.DataFrame:
        if not concept_code:
            raise ProviderError("concept_code 不能为空")
        raw = with_retry(
            lambda: self._pro.ths_member(ts_code=concept_code),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({c: pd.Series(dtype="object") for c in CONCEPT_MEMBER_COLUMNS})
        out = pd.DataFrame({
            "concept_code": raw["ts_code"].astype("object"),
            "code": raw["con_code"].map(normalize_code),
            "name": raw["con_name"].astype("object") if "con_name" in raw else pd.NA,
        })
        return out.reset_index(drop=True)
