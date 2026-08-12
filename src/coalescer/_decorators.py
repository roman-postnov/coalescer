from __future__ import annotations

import asyncio
import functools
import inspect
from collections.abc import Awaitable, Callable, Coroutine, Hashable
from typing import Any, ParamSpec, TypeVar, overload

from coalescer._async_group import Coalescer
from coalescer._keys import KeyBuilder, build_key

__all__ = ["coalesce"]

P = ParamSpec("P")
T = TypeVar("T")

_Decorated = Callable[P, Coroutine[Any, Any, T]]


def _is_async_callable(fn: object) -> bool:
    return not isinstance(fn, type) and (
        inspect.iscoroutinefunction(fn) or (callable(fn) and inspect.iscoroutinefunction(fn.__call__))
    )


@overload
def coalesce(func: Callable[P, Awaitable[T]], /) -> _Decorated[P, T]: ...


@overload
def coalesce(
    *,
    key: Hashable | None = ...,
    key_builder: KeyBuilder | None = ...,
    noself: bool = ...,
    group: Coalescer | None = ...,
    timeout: float | None = ...,
) -> Callable[[Callable[P, Awaitable[T]]], _Decorated[P, T]]: ...


def coalesce(
    func: Callable[P, Awaitable[T]] | None = None,
    /,
    *,
    key: Hashable | None = None,
    key_builder: KeyBuilder | None = None,
    noself: bool = False,
    group: Coalescer | None = None,
    timeout: float | None = None,
) -> _Decorated[P, T] | Callable[[Callable[P, Awaitable[T]]], _Decorated[P, T]]:
    """Collapse concurrent calls that share a key into one execution.

        @coalesce()
        async def get_article(article_id: int) -> dict:
            return await load_article_from_db(article_id)

    Works bare (``@coalesce``) or called (``@coalesce(...)``). Calls are keyed by
    the function identity and its arguments, so different arguments are
    different flights and never share a result.

    The decorated function carries its group as a ``.coalescer`` attribute. Type
    checkers do not see it — pass your own ``group=`` when you need typed access
    to :meth:`Coalescer.forget`.

    :param key: Fixed key for every call, ignoring the arguments.
    :param key_builder: Called as ``key_builder(func, *args, **kwargs)``, the
        same way cache decorators call theirs, so a single callable can serve
        both synchronous and asynchronous code.
    :param noself: Leave ``self`` out of the key, so calls on different
        instances of the same class coalesce together.
    :param group: Share one asynchronous :class:`Coalescer` across several
        functions. By default each decorated function gets its own, and their
        keys can never collide.
    :param timeout: Seconds this caller waits before giving up, raising
        ``asyncio.TimeoutError``. The deadline belongs to the caller, not to the
        flight: it never touches the shared work while somebody else is still
        waiting, and it starts when this call joins rather than at takeoff.
    """

    if group is not None and not isinstance(group, Coalescer):
        raise TypeError(
            "@coalesce needs a coalescer.Coalescer for group=. The synchronous group cannot "
            "coalesce coroutines. For synchronous functions use coalescer.sync.coalesce."
        )

    def decorate(fn: Callable[P, Awaitable[T]]) -> _Decorated[P, T]:
        if not _is_async_callable(fn):
            raise TypeError(
                f"@coalesce expects an async function, got {getattr(fn, '__name__', fn)!r}. "
                "For other awaitable-returning callables use Coalescer().do(...) directly."
            )
        if noself and not inspect.isfunction(fn):
            raise TypeError(
                f"@coalesce(noself=True) has no self to drop from {getattr(fn, '__name__', fn)!r}. "
                "Decorate the function itself, or drop noself."
            )
        # NaN slips through `timeout <= 0`, then fires a TimeoutError over work that had finished.
        if timeout is not None and not timeout > 0:
            raise ValueError(
                f"@coalesce(timeout={timeout!r}) is not a deadline the call can meet. "
                "Pass a positive number of seconds, or None for no deadline."
            )

        coalescer = Coalescer() if group is None else group

        @functools.wraps(fn)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            flight_key = build_key(
                fn,
                args,
                kwargs,
                key=key,
                key_builder=key_builder,
                noself=noself,
            )
            call = coalescer.do(flight_key, fn, *args, **kwargs)
            if timeout is None:
                return await call

            return await asyncio.wait_for(call, timeout)

        wrapper.coalescer = coalescer  # type: ignore[attr-defined]
        return wrapper

    if func is not None:
        return decorate(func)
    return decorate
