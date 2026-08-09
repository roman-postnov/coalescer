from __future__ import annotations

import asyncio
import inspect

import pytest

from coalescer import Coalescer, coalesce
from tests.helpers import FakeDB

pytestmark = pytest.mark.asyncio


async def test_calls_collapse_per_argument(db: FakeDB) -> None:
    @coalesce()
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id)

    results = await asyncio.gather(
        *(get_article(1) for _ in range(20)),
        *(get_article(2) for _ in range(20)),
    )

    assert db.calls == 2
    assert len(results) == 40
    assert sorted(db.queries) == [1, 2]


async def test_bare_decorator_works(db: FakeDB) -> None:
    @coalesce
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id)

    await asyncio.gather(*(get_article(1) for _ in range(10)))

    assert db.calls == 1


async def test_fixed_key_collapses_every_call(db: FakeDB) -> None:
    @coalesce(key="always-the-same")
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id)

    await asyncio.gather(get_article(1), get_article(2))

    assert db.calls == 1


async def test_an_unhashable_argument_still_coalesces(db: FakeDB) -> None:
    @coalesce()
    async def load_many(article_ids: list[int]) -> dict[str, int]:
        return await db.load(article_ids[0])

    await asyncio.gather(*(load_many([1, 2]) for _ in range(10)))

    assert db.calls == 1


async def test_custom_key_builder_decides_what_collapses(db: FakeDB) -> None:
    @coalesce(key_builder=lambda _func, article_id, **_kwargs: f"article:{article_id % 2}")
    async def get_article(article_id: int) -> dict[str, int]:
        return await db.load(article_id)

    await asyncio.gather(get_article(1), get_article(3), get_article(2))

    assert db.calls == 2


async def test_distinct_keys_stay_apart_in_a_shared_group(db: FakeDB) -> None:
    group = Coalescer()

    @coalesce(key="reads:k", group=group)
    async def read() -> dict[str, int]:
        return await db.load(1)

    @coalesce(key="writes:k", group=group)
    async def write() -> dict[str, int]:
        return await db.load(2)

    await asyncio.gather(read(), write())

    assert db.calls == 2


async def test_a_shared_group_collapses_across_functions(db: FakeDB) -> None:
    group = Coalescer()

    @coalesce(key="article:1", group=group)
    async def from_handler() -> dict[str, int]:
        return await db.load(1)

    @coalesce(key="article:1", group=group)
    async def from_background_job() -> dict[str, int]:
        return await db.load(1)

    results = await asyncio.gather(from_handler(), from_background_job())

    assert db.calls == 1
    assert results[0] is results[1]


async def test_forget_through_a_shared_group(db: FakeDB) -> None:
    group = Coalescer()

    @coalesce(key="article:1", group=group)
    async def get_article() -> dict[str, int]:
        return await db.load(1, delay=0.05)

    first = asyncio.create_task(get_article())
    await asyncio.sleep(0)
    assert group.forget("article:1") is True
    second = asyncio.create_task(get_article())

    await asyncio.gather(first, second)

    assert db.calls == 2


class PerInstance:
    def __init__(self, db: FakeDB) -> None:
        self.db = db

    @coalesce()
    async def load(self, article_id: int) -> dict[str, int]:
        return await self.db.load(article_id)


class Shared:
    def __init__(self, db: FakeDB) -> None:
        self.db = db

    @coalesce(noself=True)
    async def load(self, article_id: int) -> dict[str, int]:
        return await self.db.load(article_id)


async def test_instances_get_their_own_flights_by_default(db: FakeDB) -> None:
    await asyncio.gather(PerInstance(db).load(1), PerInstance(db).load(1))

    assert db.calls == 2


async def test_noself_collapses_across_instances(db: FakeDB) -> None:
    await asyncio.gather(Shared(db).load(1), Shared(db).load(1))

    assert db.calls == 1


async def test_the_same_instance_always_collapses(db: FakeDB) -> None:
    service = PerInstance(db)

    await asyncio.gather(service.load(1), service.load(1))

    assert db.calls == 1


async def test_decorator_preserves_the_wrapped_function() -> None:
    @coalesce()
    async def get_article(article_id: int) -> dict[str, int]:
        """Load one article."""
        return {"id": article_id}

    assert get_article.__name__ == "get_article"
    assert get_article.__doc__ == "Load one article."
    assert list(inspect.signature(get_article).parameters) == ["article_id"]


async def test_decorated_function_exposes_its_group() -> None:
    @coalesce()
    async def get_article() -> None:
        return None

    assert isinstance(get_article.coalescer, Coalescer)  # type: ignore[attr-defined]


async def test_a_sync_function_is_rejected_at_decoration_time() -> None:
    def get_article(article_id: int) -> dict[str, int]:
        return {"id": article_id}

    with pytest.raises(TypeError, match="async function"):
        coalesce()(get_article)  # type: ignore[arg-type]
