"""akshare 行情数据源（免费可选源：sina / 腾讯）。

是否启用由 config 的 data.source 决定（与 tushare 互为可选源，系统不自动切换）。
同一实现用 source 区分：
- source="sina"    -> ak.stock_zh_a_daily
    列：date, open, high, low, close, volume(股), amount(元), outstanding_share, turnover(比例)
- source="tencent" -> ak.stock_zh_a_hist_tx
    列：date, open, close, high, low, amount  —— 注意：腾讯的 "amount" 实为成交量(手)，
    无成交额、无换手率。volume = amount * 100；amount / turnover 置空。

代码归一与单位统一同 schema（volume=股、amount=元）。
所有网络调用经 throttle + with_retry，控制频次、规避封 IP。
"""
from __future__ import annotations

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

# schema 复权口径 -> akshare adjust 参数（不复权用空串）
_ADJ_MAP = {ADJUST_QFQ: "qfq", ADJUST_HFQ: "hfq", ADJUST_NONE: ""}

_SUPPORTED_SOURCES = {"sina", "tencent"}


def _ymd(date_str: str) -> str:
    return str(date_str).replace("-", "").strip()


class AkshareProvider(MarketDataProvider):
    """akshare 行情 provider，按 source 适配 sina / 腾讯。

    构造参数：
    - settings: 全局配置 dict（读取 request_sleep / max_retries）。
    - source: "sina" 或 "tencent"。
    - ak_module: 仅用于测试注入；为 None 时用真实 akshare。
    """

    def __init__(self, settings: dict | None = None, *, source: str = "sina", ak_module=None) -> None:
        source = (source or "sina").strip().lower()
        if source not in _SUPPORTED_SOURCES:
            raise ProviderError(
                f"不支持的 akshare source: {source!r}，可用 {sorted(_SUPPORTED_SOURCES)}"
            )
        self._source = source
        settings = settings or {}
        dcfg = settings.get("data", {}) if isinstance(settings, dict) else {}
        self._throttle = Throttle(dcfg.get("request_sleep", 0.3))
        self._max_retries = int(dcfg.get("max_retries", 3))
        if ak_module is not None:
            self._ak = ak_module
        else:
            import akshare as ak  # 延迟导入
            self._ak = ak

    @property
    def name(self) -> str:
        return self._source

    def get_stock_list(self) -> pd.DataFrame:
        raw = with_retry(
            self._ak.stock_info_a_code_name,
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({"code": pd.Series(dtype="object"),
                                 "name": pd.Series(dtype="object")})
        out = pd.DataFrame({
            "code": raw["code"].map(normalize_code),
            "name": raw["name"].astype("object"),
        })
        return out.reset_index(drop=True)

    def get_trade_calendar(self) -> pd.DataFrame:
        raw = with_retry(
            self._ak.tool_trade_date_hist_sina,
            retries=self._max_retries,
            throttle=self._throttle,
        )
        if raw is None or len(raw) == 0:
            return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
        dates = pd.to_datetime(raw["trade_date"])
        return pd.DataFrame({"date": dates}).sort_values("date").reset_index(drop=True)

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
        symbol = to_provider_symbol(std_code, self._source)
        ak_adjust = _ADJ_MAP[adjust]

        if self._source == "sina":
            raw = with_retry(
                lambda: self._ak.stock_zh_a_daily(
                    symbol=symbol,
                    start_date=_ymd(start_date),
                    end_date=_ymd(end_date),
                    adjust=ak_adjust,
                ),
                retries=self._max_retries,
                throttle=self._throttle,
            )
            return self._sina_to_schema(raw, std_code, adjust)

        raw = with_retry(
            lambda: self._ak.stock_zh_a_hist_tx(
                symbol=symbol,
                start_date=_ymd(start_date),
                end_date=_ymd(end_date),
                adjust=ak_adjust,
            ),
            retries=self._max_retries,
            throttle=self._throttle,
        )
        return self._tencent_to_schema(raw, std_code, adjust)

    def _sina_to_schema(self, raw, std_code: str, adjust: str) -> pd.DataFrame:
        if raw is None or len(raw) == 0:
            return empty_daily()
        df = pd.DataFrame()
        df["date"] = pd.to_datetime(raw["date"])
        df["code"] = std_code
        for col in ("open", "high", "low", "close", "volume"):
            df[col] = pd.to_numeric(raw[col], errors="coerce")
        df["amount"] = pd.to_numeric(raw["amount"], errors="coerce") if "amount" in raw else pd.NA
        df["turnover"] = pd.to_numeric(raw["turnover"], errors="coerce") if "turnover" in raw else pd.NA
        return self._finalize(df, adjust)

    def _tencent_to_schema(self, raw, std_code: str, adjust: str) -> pd.DataFrame:
        if raw is None or len(raw) == 0:
            return empty_daily()
        df = pd.DataFrame()
        df["date"] = pd.to_datetime(raw["date"])
        df["code"] = std_code
        for col in ("open", "high", "low", "close"):
            df[col] = pd.to_numeric(raw[col], errors="coerce")
        # 腾讯的 amount 实为成交量(手) -> 股
        df["volume"] = pd.to_numeric(raw["amount"], errors="coerce") * 100
        df["amount"] = pd.NA
        df["turnover"] = pd.NA
        return self._finalize(df, adjust)

    def _finalize(self, df: pd.DataFrame, adjust: str) -> pd.DataFrame:
        for col in ("amount", "turnover"):
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
        df["source"] = self.name
        df["adjust"] = adjust
        df["fetched_at"] = pd.Timestamp.now()
        df = df[ALL_DAILY_COLUMNS]
        return df.sort_values("date").reset_index(drop=True)
