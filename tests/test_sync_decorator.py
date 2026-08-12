from __future__ import annotations

import asyncio
import inspect
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest

import coalescer
from coalescer.sync import Coalescer, coalesce
from tests.helpers import SyncCalls


def concurrent_calls(fn: object, *args: int, count: int = 10) -> list[object]:
    assert callable(fn)
    start = threading.Barrier(count)

    def call() -> object:
        start.wait()
        return fn(*args)

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(call) for _ in range(count)]
        return [future.result(timeout=1) for future in futures]


def test_calls_collapse_per_argument() -> None:
    calls = SyncCalls()

    @coalesce()
    def get_article(article_id: int) -> dict[str, int]:
        return calls.load(article_id)

    start = threading.Barrier(20)

    def call(article_id: int) -> dict[str, int]:
        start.wait()
        return get_article(article_id)

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(call, 1) for _ in range(10)]
        futures += [pool.submit(call, 2) for _ in range(10)]
        results = [future.result(timeout=1) for future in futures]

    assert calls.count == 2
    assert len(results) == 20
    assert sorted(calls.arguments) == [1, 2]


def test_bare_decorator_works() -> None:
    calls = SyncCalls()

    @coalesce
    def get_article(article_id: int) -> dict[str, int]:
        return calls.load(article_id)

    concurrent_calls(get_article, 1)

    assert calls.count == 1


def test_fixed_and_custom_keys_decide_what_collapses() -> None:
    fixed_calls = SyncCalls()

    @coalesce(key="fixed")
    def fixed(article_id: int) -> dict[str, int]:
        return fixed_calls.load(article_id)

    fixed_start = threading.Barrier(2)

    def call_fixed(article_id: int) -> dict[str, int]:
        fixed_start.wait()
        return fixed(article_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(call_fixed, article_id) for article_id in (1, 2)]
        [future.result(timeout=1) for future in results]
    assert fixed_calls.count == 1

    custom_calls = SyncCalls()

    @coalesce(key_builder=lambda _func, article_id: f"article:{article_id % 2}")
    def custom(article_id: int) -> dict[str, int]:
        return custom_calls.load(article_id)

    custom_start = threading.Barrier(3)

    def call_custom(article_id: int) -> dict[str, int]:
        custom_start.wait()
        return custom(article_id)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = [pool.submit(call_custom, article_id) for article_id in (1, 3, 2)]
        [future.result(timeout=1) for future in results]
    assert custom_calls.count == 2


def test_shared_group_collapses_across_functions() -> None:
    group = Coalescer()
    calls = SyncCalls()

    @coalesce(key="article:1", group=group)
    def from_handler() -> dict[str, int]:
        return calls.load(1)

    @coalesce(key="article:1", group=group)
    def from_background_job() -> dict[str, int]:
        return calls.load(1)

    start = threading.Barrier(2)

    def call(fn: Callable[[], dict[str, int]]) -> dict[str, int]:
        start.wait()
        return fn()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call, fn) for fn in (from_handler, from_background_job)]
        results = [future.result(timeout=1) for future in futures]

    assert calls.count == 1
    assert results[0] is results[1]


class PerInstance:
    def __init__(self, calls: SyncCalls) -> None:
        self.calls = calls

    @coalesce()
    def load(self, article_id: int) -> dict[str, int]:
        return self.calls.load(article_id)


class Shared:
    calls: SyncCalls

    def __init__(self, calls: SyncCalls) -> None:
        type(self).calls = calls

    @coalesce(noself=True)
    def load(self, article_id: int) -> dict[str, int]:
        return self.calls.load(article_id)


def test_methods_are_per_instance_by_default() -> None:
    calls = SyncCalls()
    start = threading.Barrier(2)

    def call(instance: PerInstance) -> dict[str, int]:
        start.wait()
        return instance.load(1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call, instance) for instance in (PerInstance(calls), PerInstance(calls))]
        [future.result(timeout=1) for future in futures]

    assert calls.count == 2


def test_noself_collapses_across_instances() -> None:
    calls = SyncCalls()
    start = threading.Barrier(2)

    def call(instance: Shared) -> dict[str, int]:
        start.wait()
        return instance.load(1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call, instance) for instance in (Shared(calls), Shared(calls))]
        [future.result(timeout=1) for future in futures]

    assert calls.count == 1


def test_decorator_preserves_the_function_and_exposes_the_group() -> None:
    @coalesce()
    def get_article(article_id: int) -> dict[str, int]:
        """Load one article."""
        return {"id": article_id}

    assert get_article.__name__ == "get_article"
    assert get_article.__doc__ == "Load one article."
    assert list(inspect.signature(get_article).parameters) == ["article_id"]
    assert isinstance(get_article.coalescer, Coalescer)  # type: ignore[attr-defined]


def test_a_sync_callable_object_is_accepted() -> None:
    calls = SyncCalls()

    class Loader:
        def __call__(self, article_id: int) -> dict[str, int]:
            return calls.load(article_id)

    load = coalesce()(Loader())

    concurrent_calls(load, 1)

    assert calls.count == 1


def test_noself_is_rejected_where_there_is_no_self_to_drop() -> None:
    class Loader:
        def __call__(self) -> None:
            return None

    with pytest.raises(TypeError, match="no self to drop"):
        coalesce(noself=True)(Loader())

    with pytest.raises(TypeError, match="no self to drop"):
        coalesce(noself=True)(Loader().__call__)


def test_a_group_of_the_wrong_kind_is_rejected_at_decoration_time() -> None:
    with pytest.raises(TypeError, match=r"needs a coalescer\.sync\.Coalescer"):
        coalesce(group=coalescer.Coalescer())  # type: ignore[call-overload]


def test_a_class_is_rejected_at_decoration_time() -> None:
    class Loader:
        def __call__(self) -> None:
            return None

    with pytest.raises(TypeError, match="synchronous function"):
        coalesce()(Loader)


def test_async_callables_are_rejected_at_decoration_time() -> None:
    async def load() -> None:
        await asyncio.sleep(0)

    class Loader:
        async def __call__(self) -> None:
            await asyncio.sleep(0)

    with pytest.raises(TypeError, match=r"coalescer\.coalesce"):
        coalesce()(load)

    with pytest.raises(TypeError, match=r"coalescer\.coalesce"):
        coalesce()(Loader())


def test_async_generator_callables_are_rejected_at_decoration_time() -> None:
    async def rows() -> AsyncIterator[int]:
        yield 1

    class Rows:
        async def __call__(self) -> AsyncIterator[int]:
            yield 1

    with pytest.raises(TypeError, match="synchronous function"):
        coalesce()(rows)

    with pytest.raises(TypeError, match="synchronous function"):
        coalesce()(Rows())


def test_sync_generator_callables_are_rejected_at_decoration_time() -> None:
    def rows() -> Iterator[int]:
        yield 1

    class Rows:
        def __call__(self) -> Iterator[int]:
            yield 1

    with pytest.raises(TypeError, match="synchronous function"):
        coalesce()(rows)

    with pytest.raises(TypeError, match="synchronous function"):
        coalesce()(Rows())


def test_functions_from_one_factory_stay_apart_in_a_shared_group() -> None:
    group = Coalescer()

    def make_loader(value: str) -> Callable[[], str]:
        @coalesce(group=group)
        def load() -> str:
            time.sleep(0.02)
            return value

        return load

    first, second = make_loader("first"), make_loader("second")
    start = threading.Barrier(2)

    def call(fn: Callable[[], str]) -> str:
        start.wait()
        return fn()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(call, first)
        second_future = pool.submit(call, second)
        from_first = first_future.result(timeout=1)
        from_second = second_future.result(timeout=1)

    assert (from_first, from_second) == ("first", "second")


def test_an_unkeyable_argument_says_what_to_do_about_it() -> None:
    @dataclass
    class Filters:
        since: str

    @coalesce()
    def search(filters: Filters) -> None:
        return None

    with pytest.raises(TypeError, match="key_builder"):
        search(Filters("today"))
