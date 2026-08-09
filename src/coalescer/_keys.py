from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Any

__all__ = ["KeyBuilder", "build_key", "default_key_builder"]

KeyBuilder = Callable[..., Hashable]


def default_key_builder(func: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Hashable:
    """Build a key from the function identity and its arguments.

    The parts are kept as a tuple, so the arguments are keyed by value and no
    string is built for them. Arguments that cannot be hashed — a list, a dict,
    a plain dataclass — fall back to a ``repr`` of the whole call, where module
    and qualified name are joined with ``:`` because dots live inside both.
    That fallback renders the arguments in full, so pass a ``key_builder`` when
    they are large.
    """
    module = getattr(func, "__module__", "") or ""
    qualname = getattr(func, "__qualname__", None) or repr(func)
    parts = (module, qualname, args, tuple(sorted(kwargs.items())))
    try:
        hash(parts)
    except TypeError:
        return f"{module}:{qualname}.{args!r}.{sorted(kwargs.items())!r}"
    return parts


def build_key(
    func: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    *,
    key: Hashable | None = None,
    key_builder: KeyBuilder | None = None,
    noself: bool = False,
) -> Hashable:
    """Resolve the flight key for one call, honouring the decorator options.

    ``noself`` only applies to :func:`default_key_builder`; a custom
    ``key_builder`` receives every argument, ``self`` included — a builder that
    is handed the whole call is predictable, and can drop ``self`` itself.
    """
    if key is not None:
        return key
    if key_builder is not None:
        return key_builder(func, *args, **kwargs)
    return default_key_builder(func, *(args[1:] if noself else args), **kwargs)
