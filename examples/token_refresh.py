"""One token refresh, however many callers noticed it expired.

    python examples/token_refresh.py

Drives :class:`Coalescer` directly. A refresh takes no arguments, so nothing can
be derived from the call and the key is just a fixed string.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from coalescer import Coalescer

CONCURRENCY = 50

group = Coalescer()

endpoint_calls = 0


async def refresh_token() -> str:
    global endpoint_calls
    endpoint_calls += 1
    serial = endpoint_calls  # captured now: the global moves on while we await
    print(f"  POST /oauth/token  (call #{serial})")
    await asyncio.sleep(0.1)
    return f"access-token-{serial}"


async def unprotected() -> str:
    return await refresh_token()


async def coalesced() -> str:
    return await group.do("access-token", refresh_token)


async def stampede(fn: Callable[[], Awaitable[str]], label: str) -> tuple[int, int]:
    global endpoint_calls
    endpoint_calls = 0
    print(f"{label}: {CONCURRENCY} requests find the token expired at once")
    tokens = await asyncio.gather(*(fn() for _ in range(CONCURRENCY)))
    distinct = len(set(tokens))
    print(f"  -> token endpoint calls: {endpoint_calls}, distinct tokens held: {distinct}\n")
    return endpoint_calls, distinct


async def main() -> None:
    calls, distinct = await stampede(unprotected, "without coalescer")
    assert calls == CONCURRENCY, calls
    assert distinct == CONCURRENCY, distinct

    calls, distinct = await stampede(coalesced, "with Coalescer.do()")
    assert calls == 1, calls
    assert distinct == 1, distinct

    stale = CONCURRENCY - 1
    print("the second number matters as much as the first: without coalescing, those")
    print(f"{CONCURRENCY} requests hold {CONCURRENCY} different tokens — and a provider that")
    print(f"invalidates the previous one on each refresh has just broken {stale} of them\n")

    print("coalescing is not caching: a refresh that starts later runs again")
    before = endpoint_calls
    await coalesced()
    print(f"  -> token endpoint calls: {endpoint_calls - before}")
    print("  (hold on to the token yourself — coalescer only collapses the overlap)")


if __name__ == "__main__":
    asyncio.run(main())
