"""Tushare 行情数据源（默认主源）。

接口对应（10000 积分实测可用，见 scripts/probe_tushare.py）：
- get_stock_list  -> pro.stock_basic
- get_trade_calendar -> pro.trade_cal（SSE，is_open==1）
- get_daily       -> ts.pro_bar（adj 由调用方指定，内部完成复权）

单位换算（统一到 schema：volume=股、amount=元）：
- pro_bar 的 vol 单位为“手”  -> volume = vol * 100
- pro_bar 的 amount 单位为“千元” -> amount = amount * 1000
- pro_bar 不直接返回换手率，turnover 置空（后续如需走 daily_basic 单独补）

所有网络调用经 throttle + with_retry，控制频次、规避限频/封禁。
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from data.providers.base import MarketDataProvider, ProviderError
from data.providers.throttle import Throttle, with_retry
from data.schema import (
    ADJUST_HFQ,
    ADJUST_NONE,
    ADJUST_QFQ,
    ALL_DAILY_COLUMNS,
    VALID_ADJUST,
    empty_daily,
)
from data.symbols import normalize_code, to_provider_symbol

# schema 复权口径 -> tushare pro_bar adj 参数
_ADJ_MAP = {ADJUST_QFQ: "qfq", ADJUST_HFQ: "hfq", ADJUST_NONE: None}


def _ymd(date_str: str) -> str:
    """把 '2024-01-01' / '20240101' 统一成 tushare 需要的 'YYYYMMDD'。"""
    return str(date_str).replace("-", "").strip()


def resolve_token(dcfg: dict) -> str:
    """从配置读取 Tushare token（只读 data.tushare_token，不读环境变量）。

    缺失时抛 ProviderError，提示去 secrets.yaml 配置。供行情/概念 provider 共用。
    """
    token = (dcfg or {}).get("tushare_token")
    if not token:
        raise ProviderError(
            "缺少 Tushare token：请在 config/secrets.yaml 配置 data.tushare_token"
        )
    return token


class TushareProvider(MarketDataProvider):
    """Tushare 行情 provider。

    构造参数：
    - settings: 全局配置 dict。token 只读取 data.tushare_token（来自 secrets.yaml），
      另读 data.request_sleep / max_retries。
    - pro / pro_bar: 仅用于测试注入；为 None 时用真实 tushare 客户端。
    """

    def __init__(self, settings: dict | None = None, *, pro=None, pro_bar=None) -> None:
        settings = settings or {}
        dcfg = settings.get("data", {}) if isinstance(settings, dict) else {}
        self._throttle = Throttle(dcfg.get("request_sleep", 0.3))
        self._max_retries = int(dcfg.get("max_retries", 3))

        if pro is None or pro_bar is None:
            import tushare as ts  # 延迟导入，便于无 token 环境下仅做测试注入

            real_pro = ts.pro_api(resolve_token(dcfg))
            self._pro = pro if pro is not None else real_pro
            self._pro_bar = pro_bar if pro_bar is not None else ts.pro_bar
        else:
            self._pro = pro
            self._pro_bar = pro_bar

    @property
    def name(self) -> str:
        return "tushare"

    def get_stock_list(self) -> pd.DataFrame:
        raw = with_retry(
            lambda: self._pro.stock_basic(
                exchange="", list_status="L", fields="ts_code,name"
            ),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({"code": pd.Series(dtype="object"),
                                 "name": pd.Series(dtype="object")})
        out = pd.DataFrame({
            "code": raw["ts_code"].map(normalize_code),
            "name": raw["name"].astype("object"),
        })
        return out.reset_index(drop=True)

    def get_trade_calendar(
        self, start_date: str = "19901219", end_date: str | None = None
    ) -> pd.DataFrame:
        end_date = end_date or dt.date.today().strftime("%Y%m%d")
        raw = with_retry(
            lambda: self._pro.trade_cal(
                exchange="SSE", start_date=_ymd(start_date), end_date=_ymd(end_date)
            ),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
        open_days = raw[raw["is_open"] == 1]
        dates = pd.to_datetime(open_days["cal_date"], format="%Y%m%d")
        return (
            pd.DataFrame({"date": dates})
            .sort_values("date")
            .reset_index(drop=True)
        )

    def get_daily(
        self,
        code: str,
        start_date: str,
        end_date: str,
        adjust: str = ADJUST_QFQ,
    ) -> pd.DataFrame:
        if adjust not in VALID_ADJUST:
            raise ProviderError(f"非法复权口径: {adjust!r}，允许 {VALID_ADJUST}")
        std_code = normalize_code(code)
        ts_code = to_provider_symbol(std_code, "tushare")
        adj = _ADJ_MAP[adjust]
        raw = with_retry(
            lambda: self._pro_bar(
                api=self._pro,
                ts_code=ts_code,
                adj=adj,
                start_date=_ymd(start_date),
                end_date=_ymd(end_date),
            ),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        return self._to_schema(raw, std_code, adjust)

    def _to_schema(self, raw, std_code: str, adjust: str) -> pd.DataFrame:
        if raw is None or len(raw) == 0:
            return empty_daily()
        df = pd.DataFrame()
        df["date"] = pd.to_datetime(raw["trade_date"], format="%Y%m%d")
        df["code"] = std_code
        for col in ("open", "high", "low", "close"):
            df[col] = pd.to_numeric(raw[col], errors="coerce")
        # 手 -> 股
        df["volume"] = pd.to_numeric(raw["vol"], errors="coerce") * 100
        # 千元 -> 元
        df["amount"] = pd.to_numeric(raw["amount"], errors="coerce") * 1000
        df["turnover"] = np.nan  # pro_bar 不提供换手率，置空
        df["source"] = self.name
        df["adjust"] = adjust
        df["fetched_at"] = pd.Timestamp.now()
        df = df[ALL_DAILY_COLUMNS]
        return df.sort_values("date").reset_index(drop=True)
