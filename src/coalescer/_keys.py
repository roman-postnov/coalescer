from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Any

__all__ = ["KeyBuilder", "build_key", "default_key_builder"]

KeyBuilder = Callable[..., Hashable]

_SNAPSHOT = object()
# Typed as object so that mypy allows the identity check against a subclass's own __eq__.
_DICT_EQ: object = dict.__eq__


def _snapshot(value: Any) -> Any:
    """Rewrite the builtin containers into hashable snapshots, leaving the rest alone."""
    kind = type(value)
    if isinstance(value, (list, tuple)):
        return (_SNAPSHOT, kind, tuple([_snapshot(item) for item in value]))
    if isinstance(value, dict):
        pairs = [(name, _snapshot(item)) for name, item in value.items()]
        # A mapping with an __eq__ of its own may compare by order, as OrderedDict does; keep it.
        return (_SNAPSHOT, kind, frozenset(pairs) if kind.__eq__ is _DICT_EQ else tuple(pairs))
    if isinstance(value, (set, frozenset)):
        return (_SNAPSHOT, kind, frozenset(value))
    return value


def default_key_builder(func: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Hashable:
    """Build a key from the function itself and its arguments.

    The parts are kept as a tuple, so the arguments are keyed by value and no
    string is built for them. A list, dict, set or tuple is keyed by a snapshot
    of what it holds; anything else that cannot be hashed raises ``TypeError``,
    since keying it would mean deciding what its author meant by equal.
    """
    parts: Hashable = (func, args, tuple(sorted(kwargs.items())))
    try:
        hash(parts)
    except TypeError:
        pass
    else:
        return parts

    try:
        parts = (func, _snapshot(args), tuple(sorted((name, _snapshot(v)) for name, v in kwargs.items())))
        hash(parts)
    except (TypeError, RecursionError):
        raise TypeError(
            "coalescer: cannot build a default key for this call. Pass a key_builder or a fixed "
            "key — or noself=True, if it is self that cannot be keyed."
        ) from None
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
