"""数据源适配层抽象接口。

所有数据源（akshare、tushare、baostock 等）都实现该接口，向上只暴露符合
data.schema 标准的 DataFrame，屏蔽各源字段名、单位、代码格式差异。

新增数据源时只需新增一个实现本接口的 provider，不改 factors/ 与 strategies/。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

from data.schema import ADJUST_QFQ


class ProviderError(Exception):
    """数据源相关错误（配置缺失、取数失败、字段缺失等）。"""


class MarketDataProvider(ABC):
    """行情数据源统一接口。"""

    @property
    @abstractmethod
    def name(self) -> str:
        """数据源名称，会写入数据的 source 字段。"""
        raise NotImplementedError

    @abstractmethod
    def get_stock_list(self) -> pd.DataFrame:
        """返回全 A 股列表，至少包含列 `code`(6位标准化) 与 `name`。"""
        raise NotImplementedError

    @abstractmethod
    def get_trade_calendar(self) -> pd.DataFrame:
        """返回交易日历，包含列 `date`(datetime64)。"""
        raise NotImplementedError

    @abstractmethod
    def get_daily(
        self,
        code: str,
        start_date: str,
        end_date: str,
        adjust: str = ADJUST_QFQ,
    ) -> pd.DataFrame:
        """返回单只股票日线，符合 data.schema 的标准字段。

        约定：
        - 入参 code 接受任意写法，内部用 data.symbols 归一化。
        - 成交量单位为“股”，成交额为“元”。
        - 结果带 source / adjust / fetched_at 元信息。
        """
        raise NotImplementedError


class ConceptDataProvider(ABC):
    """概念题材数据源统一接口（概念列表 / 当日涨跌幅排名 / 成分股）。

    概念用 concept_code 标识（如 Tushare 的 `885810.TI`），不归一化为 6 位；
    成分股 code 统一归一化为 6 位纯数字。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """数据源名称。"""
        raise NotImplementedError

    @abstractmethod
    def get_concept_list(self) -> pd.DataFrame:
        """返回概念列表，至少包含列 `concept_code`、`concept_name`。"""
        raise NotImplementedError

    @abstractmethod
    def get_concept_ranking(self, trade_date: str, top_n: int | None = None) -> pd.DataFrame:
        """返回某交易日概念涨跌幅排名。

        列：`date`、`concept_code`、`concept_name`、`pct_change`、`rank`。
        按 pct_change 降序，rank 从 1 开始；top_n 非 None 时只返回前 N。
        """
        raise NotImplementedError

    @abstractmethod
    def get_concept_members(self, concept_code: str) -> pd.DataFrame:
        """返回某概念成分股，列：`concept_code`、`code`(6位)、`name`。"""
        raise NotImplementedError
