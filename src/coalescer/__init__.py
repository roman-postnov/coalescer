"""Collapse concurrent duplicate calls into a single execution.

When several callers ask for the same thing at once, only the first call runs;
the others wait for it and share its result. Duplicate concurrent work is pure
waste wherever it happens — refreshing an expired token, fetching the same page
from a rate-limited upstream, or repopulating a cache entry that has just
expired (a cache stampede).

It is not a cache: keys live only as long as the work is in the air.

This is the asyncio API; the same one for threads lives in ``coalescer.sync``.
"""

from __future__ import annotations

from coalescer._async_group import Coalescer
from coalescer._decorators import coalesce
from coalescer._keys import KeyBuilder, build_key, default_key_builder

__version__ = "0.3.0"

__all__ = [
    "Coalescer",
    "KeyBuilder",
    "__version__",
    "build_key",
    "coalesce",
    "default_key_builder",
]
