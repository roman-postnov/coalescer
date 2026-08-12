"""Thread-safe request coalescing for synchronous code.

The first caller for a key runs the function in its own thread. Other threads
asking for the same key while it is in progress wait for and share its result.
No threads are created by this module.
"""

from __future__ import annotations

from coalescer._sync_decorators import coalesce
from coalescer._sync_group import Coalescer

__all__ = ["Coalescer", "coalesce"]
