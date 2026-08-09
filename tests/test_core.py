from __future__ import annotations

import asyncio

import pytest

from coalescer import Coalescer
from tests.helpers import FakeDB

pytestmark = pytest.mark.asyncio


async def test_concurrent_calls_collapse_into_one(db: FakeDB) -> None:
    group = Coalescer()

    results = await asyncio.gather(*(group.do("article:1", db.load, 1) for _ in range(50)))

    assert db.calls == 1
    assert all(result is results[0] for result in results)


async def test_different_keys_do_not_collapse(db: FakeDB) -> None:
    group = Coalescer()

    results = await asyncio.gather(*(group.do(f"article:{i % 5}", db.load, i % 5) for i in range(50)))

    assert db.calls == 5
    assert {result["id"] for result in results} == {0, 1, 2, 3, 4}


async def test_sequential_calls_are_not_cached(db: FakeDB) -> None:
    group = Coalescer()

    await group.do("article:1", db.load, 1)
    await group.do("article:1", db.load, 1)

    assert db.calls == 2


async def test_registry_is_empty_once_the_flight_lands(db: FakeDB) -> None:
    group = Coalescer()

    await asyncio.gather(*(group.do("article:1", db.load, 1) for _ in range(10)))

    assert len(group) == 0


async def test_keyword_arguments_reach_the_function(db: FakeDB) -> None:
    group = Coalescer()

    await group.do("article:1", db.load, 1, delay=0.0)

    assert db.queries == [1]


async def test_exception_is_shared_by_every_waiter() -> None:
    group = Coalescer()
    calls = 0

    async def boom() -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        raise RuntimeError("db is down")

    results = await asyncio.gather(*(group.do("k", boom) for _ in range(10)), return_exceptions=True)

    assert calls == 1
    assert all(result is results[0] for result in results)
    assert isinstance(results[0], RuntimeError)


async def test_failure_is_not_remembered() -> None:
    group = Coalescer()
    calls = 0

    async def boom() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("db is down")

    for _ in range(2):
        with pytest.raises(RuntimeError):
            await group.do("k", boom)

    assert calls == 2
    assert len(group) == 0


async def test_a_finished_flight_is_never_reused() -> None:
    group = Coalescer()
    calls = 0

    async def work() -> int:
        nonlocal calls
        calls += 1
        return calls

    async def latecomer() -> int:
        await asyncio.sleep(0)
        return await group.do("k", work)

    first = asyncio.create_task(group.do("k", work))
    second = asyncio.create_task(latecomer())

    assert await first == 1
    assert await second == 2
    assert calls == 2


async def test_forget_starts_a_new_flight_and_keeps_the_current_one(db: FakeDB) -> None:
    group = Coalescer()

    first = asyncio.create_task(group.do("article:1", db.load, 1, delay=0.05))
    await asyncio.sleep(0)
    assert group.forget("article:1") is True

    second = asyncio.create_task(group.do("article:1", db.load, 1, delay=0.0))

    assert await second == {"id": 1}
    assert await first == {"id": 1}
    assert db.calls == 2
    assert len(group) == 0


async def test_forget_reports_when_there_was_nothing_to_forget(db: FakeDB) -> None:
    group = Coalescer()
    assert group.forget("nobody") is False

    flight = asyncio.create_task(group.do("article:1", db.load, 1, delay=0.05))
    await asyncio.sleep(0)

    assert group.forget("nobody") is False
    assert await flight == {"id": 1}


async def test_unhashable_key_is_rejected_with_a_useful_message(db: FakeDB) -> None:
    group = Coalescer()

    with pytest.raises(TypeError, match="hashable"):
        await group.do({"article": 1}, db.load, 1)  # type: ignore[arg-type]


async def test_repr_reports_flights_in_the_air(db: FakeDB) -> None:
    group = Coalescer()

    flight = asyncio.create_task(group.do("article:1", db.load, 1, delay=0.02))
    await asyncio.sleep(0)
    assert repr(group) == "<Coalescer in_flight=1>"

    await flight
    assert repr(group) == "<Coalescer in_flight=0>"
