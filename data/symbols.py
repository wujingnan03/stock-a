"""股票代码归一化与市场识别。

系统内部统一使用 6 位纯数字代码（如 `000001`）。不同数据源需要不同写法：
- sina / 腾讯：带市场前缀小写，如 `sz000001`、`sh600000`、`bj920819`
- tushare：带市场后缀大写（ts_code），如 `000001.SZ`、`600000.SH`、`920819.BJ`
- eastmoney：6 位纯数字，如 `000001`

market 取值统一为 `sh` / `sz` / `bj`。
"""
import re

_SUFFIX_RE = re.compile(r"\.(sh|sz|bj)$", re.IGNORECASE)
_PREFIX_RE = re.compile(r"^(sh|sz|bj)", re.IGNORECASE)
_CODE_RE = re.compile(r"^\d{6}$")

# 各数据源期望的 symbol 写法
_PREFIXED_PROVIDERS = {"sina", "tencent"}  # 小写前缀：sz000001
_SUFFIXED_PROVIDERS = {"tushare"}          # 大写后缀：000001.SZ
_PLAIN_PROVIDERS = {"eastmoney"}           # 纯数字：000001


def normalize_code(code: str) -> str:
    """把各种写法的代码归一为 6 位纯数字。

    支持：`000001`、`sz000001`、`SZ000001`、`000001.SZ`、`600000.sh` 等。
    非法输入抛 ValueError；非字符串抛 TypeError。
    """
    if not isinstance(code, str):
        raise TypeError(f"代码必须是字符串，收到 {type(code)}")
    c = code.strip()
    c = _SUFFIX_RE.sub("", c)
    c = _PREFIX_RE.sub("", c)
    if not _CODE_RE.match(c):
        raise ValueError(f"无法解析为 6 位股票代码: {code!r}")
    return c


def detect_market(code: str) -> str:
    """识别市场：返回 `sh` / `sz` / `bj`。

    规则（面向 A 股个股）：
    - 北交所：`920` 开头，或 4 / 8 开头（含 43/83/87/88 等老三板与精选层）
    - 上交所：6 开头（含 688 科创板），或 `900` 沪 B 股
    - 深交所：0 / 2 / 3 开头（含 002 中小板、300/301 创业板、200 深 B 股）
    """
    c = normalize_code(code)
    if c.startswith("920") or c[0] in ("4", "8"):
        return "bj"
    if c[0] == "6" or c.startswith("900"):
        return "sh"
    if c[0] in ("0", "2", "3"):
        return "sz"
    if c[0] == "9":  # 其余 9 开头归上交所（沪 B 股段）
        return "sh"
    raise ValueError(f"无法识别市场: {code!r}")


def to_provider_symbol(code: str, provider: str) -> str:
    """把标准代码转换成指定数据源期望的 symbol 写法。"""
    p = provider.strip().lower()
    c = normalize_code(code)
    if p in _PREFIXED_PROVIDERS:
        return f"{detect_market(c)}{c}"
    if p in _SUFFIXED_PROVIDERS:
        return f"{c}.{detect_market(c).upper()}"
    if p in _PLAIN_PROVIDERS:
        return c
    raise ValueError(f"未知数据源: {provider!r}")
