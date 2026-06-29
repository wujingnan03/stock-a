"""调用频次控制：节流 + 重试 + 退避。

数据源（尤其 akshare 走公开站点、tushare 按积分限频）对调用频率敏感，
频繁请求易触发限频或封 IP。所有 provider 的网络调用都应经过这里：
- Throttle 保证两次请求之间至少间隔 min_interval 秒；
- with_retry 在失败时按线性退避重试，最多 retries 次。
"""
from __future__ import annotations

import time
from typing import Callable, TypeVar

T = TypeVar("T")


class Throttle:
    """简单的最小间隔节流器（同一 provider 实例内串行生效）。"""

    def __init__(self, min_interval: float = 0.0) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self._last = 0.0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        now = time.monotonic()
        delta = now - self._last
        if delta < self.min_interval:
            time.sleep(self.min_interval - delta)
        self._last = time.monotonic()


def with_retry(
    fn: Callable[[], T],
    *,
    retries: int = 3,
    base_delay: float = 0.5,
    throttle: Throttle | None = None,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> T:
    """执行 fn，失败按线性退避重试。

    - retries: 最大尝试次数（含首次），<1 视为 1。
    - 每次调用前先经过 throttle.wait() 控制频次。
    - 退避：第 n 次失败后 sleep(base_delay * n)。
    - 最终仍失败则抛出最后一次异常。
    """
    attempts = max(1, int(retries))
    last_exc: BaseException | None = None
    for attempt in range(1, attempts + 1):
        if throttle is not None:
            throttle.wait()
        try:
            return fn()
        except exceptions as exc:  # noqa: BLE001
            last_exc = exc
            if attempt >= attempts:
                raise
            time.sleep(base_delay * attempt)
    assert last_exc is not None  # 不可达
    raise last_exc
