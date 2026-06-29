"""数据源工厂：按配置选择**单一**行情 provider。

数据源由 config/settings.yaml 的 data.source 决定，系统不自动切换/回退：
- get_quote_provider(settings): 按 data.source 返回唯一生效的 provider。
- get_provider(name, settings): 按名字取单个 provider。
- data.source 未配置或为未知源时直接报错，提示去 settings.yaml 配置（并列出可选值），
  绝不静默改用其它源；换源由人工改配置完成。

新增数据源：在 QUOTE_REGISTRY 注册 name -> 构造函数 即可，无需改动上层。
"""
from __future__ import annotations

from typing import Callable

from data.providers.akshare_provider import AkshareProvider
from data.providers.base import ConceptDataProvider, MarketDataProvider, ProviderError
from data.providers.concept_provider import TushareConceptProvider
from data.providers.tushare_provider import TushareProvider

# name -> 构造函数(settings) -> provider
QUOTE_REGISTRY: dict[str, Callable[[dict], MarketDataProvider]] = {
    "tushare": lambda s: TushareProvider(s),
    "sina": lambda s: AkshareProvider(s, source="sina"),
    "tencent": lambda s: AkshareProvider(s, source="tencent"),
}

# name -> 构造函数(settings) -> concept provider
CONCEPT_REGISTRY: dict[str, Callable[[dict], ConceptDataProvider]] = {
    "tushare": lambda s: TushareConceptProvider(s),
}


def available_quote_sources() -> list[str]:
    return sorted(QUOTE_REGISTRY)


def available_concept_sources() -> list[str]:
    return sorted(CONCEPT_REGISTRY)


def get_provider(name: str, settings: dict | None = None) -> MarketDataProvider:
    """按名字构造单个行情 provider。未知源抛 ProviderError。"""
    key = (name or "").strip().lower()
    if key not in QUOTE_REGISTRY:
        raise ProviderError(
            f"未知数据源: {name!r}，可用: {available_quote_sources()}"
        )
    return QUOTE_REGISTRY[key](settings or {})


def get_quote_provider(settings: dict) -> MarketDataProvider:
    """按 data.source 返回唯一生效的行情 provider。

    系统不做自动回退：data.source 未配置或为未知源时抛 ProviderError，
    提示在 config/settings.yaml 配置（并列出可选值），由人工决定用哪个源。
    """
    dcfg = (settings or {}).get("data", {})
    name = dcfg.get("source")
    if not name:
        raise ProviderError(
            "未配置行情数据源：请在 config/settings.yaml 设置 data.source"
            f"（可选: {available_quote_sources()}）"
        )
    return get_provider(name, settings)


def get_concept_provider(settings: dict) -> ConceptDataProvider:
    """按 data.concept_source 返回概念数据源。

    未配置或为未知源时抛 ProviderError，提示在 config/settings.yaml 配置（并列出可选值）。
    """
    name = (settings or {}).get("data", {}).get("concept_source")
    if not name:
        raise ProviderError(
            "未配置概念数据源：请在 config/settings.yaml 设置 data.concept_source"
            f"（可选: {available_concept_sources()}）"
        )
    key = str(name).strip().lower()
    if key not in CONCEPT_REGISTRY:
        raise ProviderError(
            f"未知概念数据源: {name!r}，可用: {available_concept_sources()}"
        )
    return CONCEPT_REGISTRY[key](settings or {})
