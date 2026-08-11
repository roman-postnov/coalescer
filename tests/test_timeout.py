from __future__ import annotations

import asyncio
import math

import pytest

from coalescer import Coalescer, coalesce
from tests.helpers import FakeDB

pytestmark = pytest.mark.asyncio


async def test_a_caller_gives_up_on_a_slow_call(db: FakeDB) -> None:
    @coalesce(timeout=0.01)
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id, delay=1)

    with pytest.raises(asyncio.TimeoutError):
        await get_article(1)


async def test_a_timed_out_caller_does_not_disturb_the_others(db: FakeDB) -> None:
    group = Coalescer()

    @coalesce(group=group, key="article:1", timeout=1)
    async def patient() -> dict[str, int]:
        return await db.load(1, delay=0.05)

    @coalesce(group=group, key="article:1", timeout=0.01)
    async def impatient() -> dict[str, int]:
        return await db.load(1, delay=0.05)

    waiting = asyncio.create_task(patient())
    await asyncio.sleep(0)

    with pytest.raises(asyncio.TimeoutError):
        await impatient()

    assert await waiting == {"id": 1}
    assert db.calls == 1


async def test_the_last_waiter_giving_up_stops_the_work() -> None:
    group = Coalescer()
    cancelled = asyncio.Event()

    @coalesce(group=group, timeout=0.01)
    async def work() -> None:
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    with pytest.raises(asyncio.TimeoutError):
        await work()

    await asyncio.wait_for(cancelled.wait(), timeout=1)
    assert len(group) == 0


async def test_the_group_is_usable_again_after_a_timeout(db: FakeDB) -> None:
    group = Coalescer()

    @coalesce(group=group, timeout=0.01)
    async def impatient() -> dict[str, int]:
        return await db.load(1, delay=1)

    @coalesce(group=group, key="article:1")
    async def get_article() -> dict[str, int]:
        return await db.load(1, delay=0.01)

    with pytest.raises(asyncio.TimeoutError):
        await impatient()

    results = await asyncio.gather(*(get_article() for _ in range(5)))

    assert all(result == {"id": 1} for result in results)
    assert db.calls == 2
    assert len(group) == 0


async def test_a_nonpositive_timeout_is_rejected_at_decoration_time() -> None:
    with pytest.raises(ValueError, match="not a deadline"):

        @coalesce(timeout=0)
        async def never_runs() -> None:
            return None


async def test_a_nan_timeout_is_rejected_at_decoration_time() -> None:
    with pytest.raises(ValueError, match="not a deadline"):

        @coalesce(timeout=math.nan)
        async def never_runs() -> None:
            return None


async def test_there_is_no_deadline_by_default(db: FakeDB) -> None:
    @coalesce()
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id, delay=0.05)

    assert await get_article(1) == {"id": 1}
