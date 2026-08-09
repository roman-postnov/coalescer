from __future__ import annotations

import asyncio
import gc
from typing import Any

import pytest

from coalescer import Coalescer
from tests.helpers import FakeDB

pytestmark = pytest.mark.asyncio


async def test_cancelling_a_follower_leaves_the_flight_alone(db: FakeDB) -> None:
    group = Coalescer()

    leader = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)
    follower = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)

    follower.cancel()
    with pytest.raises(asyncio.CancelledError):
        await follower

    assert await leader == {"id": 1}
    assert db.calls == 1


async def test_cancelling_the_leader_leaves_the_flight_alone(db: FakeDB) -> None:
    group = Coalescer()

    leader = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)
    follower = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)

    leader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await leader

    assert await follower == {"id": 1}
    assert db.calls == 1


async def test_work_stops_once_the_last_waiter_leaves() -> None:
    group = Coalescer()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def work() -> None:
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    waiters = [asyncio.create_task(group.do("k", work)) for _ in range(3)]
    await started.wait()

    for waiter in waiters:
        waiter.cancel()
    await asyncio.gather(*waiters, return_exceptions=True)

    await asyncio.wait_for(cancelled.wait(), timeout=1)
    assert len(group) == 0


async def test_a_caller_arriving_after_abandonment_gets_a_fresh_flight(db: FakeDB) -> None:
    group = Coalescer()

    abandoned = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)
    abandoned.cancel()
    with pytest.raises(asyncio.CancelledError):
        await abandoned

    assert len(group) == 0
    assert await group.do("k", db.load, 1, delay=0.0) == {"id": 1}
    assert db.calls == 2


async def test_a_waiter_timeout_does_not_disturb_the_others(db: FakeDB) -> None:
    group = Coalescer()

    patient = asyncio.create_task(group.do("k", db.load, 1, delay=0.05))
    await asyncio.sleep(0)

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(group.do("k", db.load, 1, delay=0.05), timeout=0.01)

    assert await patient == {"id": 1}
    assert db.calls == 1


async def test_failed_flight_without_waiters_is_not_reported_to_the_loop() -> None:
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    loop.set_exception_handler(lambda _loop, context: reported.append(context))

    group = Coalescer()

    async def boom() -> None:
        await asyncio.sleep(0.01)
        raise RuntimeError("db is down")

    waiter = asyncio.create_task(group.do("k", boom))
    await asyncio.sleep(0)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    await asyncio.sleep(0.05)
    gc.collect()
    await asyncio.sleep(0)

    assert reported == []


async def test_an_error_that_reaches_a_waiter_is_not_also_reported_to_the_loop() -> None:
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    loop.set_exception_handler(lambda _loop, context: reported.append(context))

    group = Coalescer()
    started = asyncio.Event()

    async def load_article() -> None:
        started.set()
        await asyncio.sleep(0.05)
        raise ConnectionError("upstream 503")

    leader = asyncio.create_task(group.do("k", load_article))
    await started.wait()
    follower = asyncio.create_task(group.do("k", load_article))
    await asyncio.sleep(0)

    follower.cancel()
    with pytest.raises(asyncio.CancelledError):
        await follower

    with pytest.raises(ConnectionError):
        await leader

    await asyncio.sleep(0.05)
    gc.collect()
    await asyncio.sleep(0)

    assert reported == []


async def test_a_flight_that_fails_while_being_cancelled_is_not_reported_to_the_loop() -> None:
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    loop.set_exception_handler(lambda _loop, context: reported.append(context))

    group = Coalescer()
    started = asyncio.Event()

    async def swallow_the_cancellation_and_fail() -> None:
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            raise RuntimeError("the driver reports its own failure") from None

    waiter = asyncio.create_task(group.do("k", swallow_the_cancellation_and_fail))
    await started.wait()

    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    await asyncio.sleep(0)
    gc.collect()
    await asyncio.sleep(0)

    assert reported == []
