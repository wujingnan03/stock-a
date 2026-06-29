"""D1: 股票代码归一化与市场识别测试。"""
import pytest

from data.symbols import normalize_code, detect_market, to_provider_symbol


class TestNormalizeCode:
    @pytest.mark.parametrize("raw,expected", [
        ("000001", "000001"),
        ("sz000001", "000001"),
        ("SZ000001", "000001"),
        ("000001.SZ", "000001"),
        ("sh600000", "600000"),
        ("600000.SH", "600000"),
        ("bj920819", "920819"),
        ("920819.BJ", "920819"),
        ("  600000  ", "600000"),
        ("000001.sz", "000001"),
    ])
    def test_normalize(self, raw, expected):
        assert normalize_code(raw) == expected

    @pytest.mark.parametrize("bad", ["", "60000", "1234567", "abcdef", "60000a", None])
    def test_invalid_raises(self, bad):
        with pytest.raises((ValueError, TypeError)):
            normalize_code(bad)


class TestDetectMarket:
    @pytest.mark.parametrize("code,market", [
        ("600000", "sh"),   # 沪主板
        ("601398", "sh"),   # 沪主板
        ("603259", "sh"),   # 沪主板
        ("605499", "sh"),   # 沪主板
        ("688981", "sh"),   # 科创板
        ("900901", "sh"),   # 沪B股
        ("000001", "sz"),   # 深主板
        ("001979", "sz"),   # 深主板
        ("002594", "sz"),   # 中小板
        ("300750", "sz"),   # 创业板
        ("301236", "sz"),   # 创业板
        ("200011", "sz"),   # 深B股
        ("830799", "bj"),   # 北交所
        ("871981", "bj"),   # 北交所
        ("430047", "bj"),   # 北交所
        ("920819", "bj"),   # 北交所新代码段
    ])
    def test_detect(self, code, market):
        assert detect_market(code) == market

    def test_detect_accepts_prefixed(self):
        assert detect_market("sh600000") == "sh"
        assert detect_market("bj920819") == "bj"


class TestToProviderSymbol:
    @pytest.mark.parametrize("code,provider,expected", [
        ("000001", "sina", "sz000001"),
        ("600000", "sina", "sh600000"),
        ("920819", "sina", "bj920819"),
        ("000001", "tencent", "sz000001"),
        ("600000", "tencent", "sh600000"),
        ("000001", "tushare", "000001.SZ"),
        ("600000", "tushare", "600000.SH"),
        ("920819", "tushare", "920819.BJ"),
        ("sz000001", "tushare", "000001.SZ"),  # 带前缀输入也能转
        ("000001", "eastmoney", "000001"),
        ("600000", "eastmoney", "600000"),
        ("sz000001", "eastmoney", "000001"),  # 带前缀输入也能转
    ])
    def test_to_provider(self, code, provider, expected):
        assert to_provider_symbol(code, provider) == expected

    def test_unknown_provider_raises(self):
        with pytest.raises(ValueError):
            to_provider_symbol("000001", "unknown_src")
