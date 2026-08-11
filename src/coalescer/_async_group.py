from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Hashable
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from typing import Any, TypeVar, cast
from weakref import WeakKeyDictionary

__all__ = ["Coalescer"]

T = TypeVar("T")

_Registry = dict[Hashable, "_Flight"]

_in_flight: ContextVar[tuple[object, ...]] = ContextVar("coalescer_in_flight", default=())


@dataclass(slots=True)
class _Flight:
    task: asyncio.Future[Any]
    mark: object
    waiters: int = 0


def _discard(registry: _Registry, key: Hashable, flight: _Flight) -> None:
    if registry.get(key) is flight:
        registry.pop(key, None)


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
        """How many keys can be joined right now, across every live loop."""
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
            mark = object()
            token = _in_flight.set((*_in_flight.get(), mark))
            try:
                flight = _Flight(task=asyncio.ensure_future(fn(*args, **kwargs)), mark=mark)
            finally:
                _in_flight.reset(token)
            registry[key] = flight
            flight.task.add_done_callback(partial(_settle, registry, key, flight))
        elif flight.mark in _in_flight.get() or flight.task is asyncio.current_task():
            raise RuntimeError(
                f"coalescer: the flight for {key!r:.60} cannot join itself. This call comes from "
                "inside the work already running for it — give the inner call a key of its own."
            )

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
