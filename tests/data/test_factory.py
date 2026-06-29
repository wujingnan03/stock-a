"""factory 测试：配置驱动选择单一 provider 与错误处理（不自动回退）。"""
import pytest

from data.providers.akshare_provider import AkshareProvider
from data.providers.base import ProviderError
from data.providers.concept_provider import TushareConceptProvider
from data.providers.factory import (
    available_concept_sources,
    available_quote_sources,
    get_concept_provider,
    get_provider,
    get_quote_provider,
)
from data.providers.tushare_provider import TushareProvider


def test_available_sources():
    assert set(available_quote_sources()) == {"tushare", "sina", "tencent"}


def test_get_quote_provider_uses_data_source():
    prov = get_quote_provider({"data": {"source": "sina", "request_sleep": 0}})
    assert isinstance(prov, AkshareProvider)
    assert prov.name == "sina"


def test_tushare_token_from_config(monkeypatch):
    # token 只从配置读取；没有环境变量也能构造
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    prov = get_quote_provider(
        {"data": {"source": "tushare", "tushare_token": "dummy-cfg-token", "request_sleep": 0}}
    )
    assert isinstance(prov, TushareProvider)


def test_tushare_env_token_is_ignored(monkeypatch):
    monkeypatch.setenv("TUSHARE_TOKEN", "ignored-env-token")
    with pytest.raises(ProviderError):
        get_quote_provider({"data": {"source": "tushare", "request_sleep": 0}})


def test_tushare_missing_token_raises(monkeypatch):
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    with pytest.raises(ProviderError):
        get_quote_provider({"data": {"source": "tushare", "request_sleep": 0}})


def test_unknown_source_raises():
    with pytest.raises(ProviderError):
        get_provider("eastmoney", {})


def test_get_quote_provider_unknown_source_raises():
    # 配了未知源：报错提示去配置，不静默换源
    with pytest.raises(ProviderError):
        get_quote_provider({"data": {"source": "nope", "request_sleep": 0}})


def test_get_quote_provider_missing_source_raises():
    # 没配 data.source：报错提示去配置
    with pytest.raises(ProviderError):
        get_quote_provider({"data": {}})


def test_available_concept_sources():
    assert set(available_concept_sources()) == {"tushare"}


def test_get_concept_provider_tushare():
    prov = get_concept_provider(
        {"data": {"concept_source": "tushare", "tushare_token": "dummy", "request_sleep": 0}}
    )
    assert isinstance(prov, TushareConceptProvider)
    assert prov.name == "tushare"


def test_get_concept_provider_missing_raises():
    with pytest.raises(ProviderError):
        get_concept_provider({"data": {}})


def test_get_concept_provider_unknown_raises():
    with pytest.raises(ProviderError):
        get_concept_provider({"data": {"concept_source": "akshare"}})
