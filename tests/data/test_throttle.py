"""throttle 测试：节流间隔与重试退避。"""
import time

import pytest

from data.providers.throttle import Throttle, with_retry


def test_throttle_enforces_min_interval():
    th = Throttle(min_interval=0.05)
    th.wait()  # 首次基本不等待
    start = time.monotonic()
    th.wait()  # 第二次应至少间隔 0.05s
    elapsed = time.monotonic() - start
    assert elapsed >= 0.04  # 留一点容差


def test_throttle_zero_interval_no_sleep():
    th = Throttle(0)
    start = time.monotonic()
    for _ in range(5):
        th.wait()
    assert time.monotonic() - start < 0.02


def test_with_retry_succeeds_after_failures():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ValueError("boom")
        return "ok"

    assert with_retry(fn, retries=3, base_delay=0) == "ok"
    assert calls["n"] == 3


def test_with_retry_raises_after_exhausting():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        raise ValueError("always")

    with pytest.raises(ValueError):
        with_retry(fn, retries=2, base_delay=0)
    assert calls["n"] == 2


def test_with_retry_runs_throttle_each_attempt():
    th = Throttle(0)  # 不真正 sleep，只验证可被调用
    seen = {"n": 0}
    orig_wait = th.wait

    def counting_wait():
        seen["n"] += 1
        orig_wait()

    th.wait = counting_wait  # type: ignore[method-assign]

    def fn():
        if seen["n"] < 2:
            raise ValueError("x")
        return 1

    assert with_retry(fn, retries=3, base_delay=0, throttle=th) == 1
    assert seen["n"] == 2
