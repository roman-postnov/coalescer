from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, TypeVar, cast

__all__ = ["Coalescer"]

T = TypeVar("T")

_Registry = dict[Hashable, "_Flight"]


@dataclass(slots=True)
class _Flight:
    future: Future[Any]
    owner: threading.Thread


def _discard(registry: _Registry, key: Hashable, flight: _Flight) -> None:
    if registry.get(key) is flight:
        registry.pop(key, None)


class Coalescer:
    """Collapses concurrent calls from multiple threads into one execution.

    This is a deduplicator, not a cache: a key exists only while its work is in
    progress. The first caller runs the function in its own thread, and callers
    arriving from other threads wait for that flight's result.

        group = Coalescer()
        article = group.do(f"article:{article_id}", load_article, article_id)

    Every waiter gets the same result object and the same exception instance;
    failures are shared but never remembered.
    """

    __slots__ = ("_lock", "_registry")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._registry: _Registry = {}

    def __len__(self) -> int:
        """How many keys can be joined right now."""
        with self._lock:
            return len(self._registry)

    def __repr__(self) -> str:
        return f"<Coalescer in_flight={len(self)}>"

    def do(
        self,
        key: Hashable,
        fn: Callable[..., T],
        /,
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Run ``fn(*args, **kwargs)``, or join the call already running for ``key``.

        ``key`` and ``fn`` are positional-only so that ``**kwargs`` can carry
        arguments of those names through to the wrapped function.
        """
        owner = threading.current_thread()
        owned_flight: _Flight | None = None

        try:
            with self._lock:
                try:
                    flight = self._registry.get(key)
                except TypeError as exc:
                    raise TypeError(
                        f"coalescer: flight key must be hashable, got {type(key).__name__}. "
                        "Return a hashable value (a string, say) from your key_builder."
                    ) from exc

                if flight is None or flight.future.done():
                    flight = _Flight(future=Future(), owner=owner)
                    # Claim ownership before publishing: an async exception can arrive between these statements.
                    owned_flight = flight
                    self._registry[key] = flight
                elif flight.owner is owner:
                    raise RuntimeError(
                        f"coalescer: the flight for {key!r:.60} cannot join itself. This call comes from "
                        "inside the work already running for it — give the inner call a key of its own."
                    )

            if owned_flight is None:
                return cast("T", flight.future.result())

            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                flight.future.set_exception(exc)
                raise
            flight.future.set_result(result)
            return result
        finally:
            if owned_flight is not None:
                if not owned_flight.future.done():
                    owned_flight.future.set_exception(
                        RuntimeError(
                            "coalescer: a flight was abandoned — the thread running it left before it "
                            "could deliver a result."
                        )
                    )
                with self._lock:
                    _discard(self._registry, key, owned_flight)

    def forget(self, key: Hashable) -> bool:
        """Stop new callers from joining the flight for ``key``.

        The flight in progress is left alone and still serves the callers
        already waiting on it; the next call starts a fresh one. Returns whether
        anything was actually forgotten.
        """
        with self._lock:
            return self._registry.pop(key, None) is not None
