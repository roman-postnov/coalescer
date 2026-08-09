from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass
from functools import partial
from typing import Any, TypeVar, cast
from weakref import WeakKeyDictionary

__all__ = ["Coalescer"]

T = TypeVar("T")

_Registry = dict[Hashable, "_Flight"]


@dataclass(slots=True)
class _Flight:
    task: asyncio.Future[Any]
    waiters: int = 0


def _discard(registry: _Registry, key: Hashable, flight: _Flight) -> None:
    if registry.get(key) is flight:
        del registry[key]


def _settle(registry: _Registry, key: Hashable, flight: _Flight, task: asyncio.Future[Any]) -> None:
    _discard(registry, key, flight)
    if not task.cancelled():
        task.exception()


class Coalescer:
    """Collapses concurrent calls that share a key into one execution.

    This is a deduplicator, not a cache: a key exists only while its work is in
    the air. Once the result is delivered the key is gone, and the next call
    runs the function again.

        group = Coalescer()
        article = await group.do(f"article:{article_id}", load_article, article_id)

    Every waiter gets the same result object and the same exception instance;
    failures are shared but never remembered.
    """

    __slots__ = ("_registries",)

    def __init__(self) -> None:
        self._registries: WeakKeyDictionary[asyncio.AbstractEventLoop, _Registry]
        self._registries = WeakKeyDictionary()

    def __len__(self) -> int:
        """How many flights are in the air, across every live loop."""
        return sum(len(registry) for registry in self._registries.values())

    def __repr__(self) -> str:
        return f"<Coalescer in_flight={len(self)}>"

    async def do(
        self,
        key: Hashable,
        fn: Callable[..., Awaitable[T]],
        /,
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Run ``fn(*args, **kwargs)``, or join the call already running for ``key``.

        ``key`` and ``fn`` are positional-only so that ``**kwargs`` can carry
        arguments of those names through to the wrapped function.
        """
        registry = self._registry()

        try:
            flight = registry.get(key)
        except TypeError as exc:
            raise TypeError(
                f"coalescer: flight key must be hashable, got {type(key).__name__}. "
                "Return a hashable value (a string, say) from your key_builder."
            ) from exc

        if flight is None or flight.task.done():
            flight = _Flight(task=asyncio.ensure_future(fn(*args, **kwargs)))
            registry[key] = flight
            flight.task.add_done_callback(partial(_settle, registry, key, flight))

        flight.waiters += 1
        try:
            await asyncio.wait([flight.task])
            return cast("T", flight.task.result())
        finally:
            flight.waiters -= 1
            if flight.waiters == 0 and not flight.task.done():
                _discard(registry, key, flight)
                flight.task.cancel()

    def forget(self, key: Hashable) -> bool:
        """Stop new callers from joining the flight for ``key``.

        The flight in progress is left alone and still serves the callers
        already waiting on it; the next call starts a fresh one. Returns whether
        anything was actually forgotten.
        """
        forgotten = False
        for registry in list(self._registries.values()):
            if registry.pop(key, None) is not None:
                forgotten = True
        return forgotten

    def _registry(self) -> _Registry:
        loop = asyncio.get_running_loop()
        registry = self._registries.get(loop)
        if registry is None:
            registry = {}
            self._registries[loop] = registry
        return registry
