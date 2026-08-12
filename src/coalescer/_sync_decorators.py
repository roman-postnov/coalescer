from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Hashable
from typing import ParamSpec, TypeVar, overload

from coalescer._keys import KeyBuilder, build_key
from coalescer._sync_group import Coalescer

__all__ = ["coalesce"]

P = ParamSpec("P")
T = TypeVar("T")

_Decorated = Callable[P, T]


def _is_sync_callable(fn: object) -> bool:
    return (
        not isinstance(fn, type)
        and callable(fn)
        and not (
            inspect.iscoroutinefunction(fn)
            or inspect.isgeneratorfunction(fn)
            or inspect.isasyncgenfunction(fn)
            or inspect.iscoroutinefunction(fn.__call__)
            or inspect.isgeneratorfunction(fn.__call__)
            or inspect.isasyncgenfunction(fn.__call__)
        )
    )


@overload
def coalesce(func: Callable[P, T], /) -> _Decorated[P, T]: ...


@overload
def coalesce(
    *,
    key: Hashable | None = ...,
    key_builder: KeyBuilder | None = ...,
    noself: bool = ...,
    group: Coalescer | None = ...,
) -> Callable[[Callable[P, T]], _Decorated[P, T]]: ...


def coalesce(
    func: Callable[P, T] | None = None,
    /,
    *,
    key: Hashable | None = None,
    key_builder: KeyBuilder | None = None,
    noself: bool = False,
    group: Coalescer | None = None,
) -> _Decorated[P, T] | Callable[[Callable[P, T]], _Decorated[P, T]]:
    """Collapse concurrent calls that share a key into one execution.

        @coalesce()
        def get_article(article_id: int) -> dict:
            return load_article_from_db(article_id)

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
    :param group: Share one synchronous :class:`Coalescer` across several
        functions. By default each decorated function gets its own, and their
        keys can never collide.
    """

    if group is not None and not isinstance(group, Coalescer):
        raise TypeError(
            "coalescer.sync.coalesce needs a coalescer.sync.Coalescer for group=. The asynchronous group cannot "
            "run a synchronous function."
        )

    def decorate(fn: Callable[P, T]) -> _Decorated[P, T]:
        if not _is_sync_callable(fn):
            raise TypeError(
                f"coalescer.sync.coalesce expects a synchronous function, got "
                f"{getattr(fn, '__name__', fn)!r}. For async functions use coalescer.coalesce."
            )
        if noself and not inspect.isfunction(fn):
            raise TypeError(
                f"@coalesce(noself=True) has no self to drop from {getattr(fn, '__name__', fn)!r}. "
                "Decorate the function itself, or drop noself."
            )

        coalescer = Coalescer() if group is None else group

        @functools.wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            flight_key = build_key(
                fn,
                args,
                kwargs,
                key=key,
                key_builder=key_builder,
                noself=noself,
            )
            return coalescer.do(flight_key, fn, *args, **kwargs)

        wrapper.coalescer = coalescer  # type: ignore[attr-defined]
        return wrapper

    if func is not None:
        return decorate(func)
    return decorate
