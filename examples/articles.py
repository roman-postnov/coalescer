"""The stampede, before and after: python examples/articles.py

Watch the SELECT lines — a hundred concurrent readers should produce exactly one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from coalescer import coalesce

ARTICLES: dict[int, dict[str, object]] = {
    1: {"id": 1, "title": "What a cache stampede looks like"},
}

CONCURRENCY = 100

queries = 0


async def load_article_from_db(article_id: int) -> dict[str, object]:
    global queries
    queries += 1
    print(f"  select * from articles where id = {article_id}")
    await asyncio.sleep(0.1)
    return ARTICLES[article_id]


async def unprotected(article_id: int) -> dict[str, object]:
    return await load_article_from_db(article_id)


@coalesce()
async def get_article(article_id: int) -> dict[str, object]:
    return await load_article_from_db(article_id)


async def hammer(fn: Callable[[int], Awaitable[dict[str, object]]], label: str) -> None:
    global queries
    queries = 0
    print(f"{label}: {CONCURRENCY} concurrent readers of article 1")
    results = await asyncio.gather(*(fn(1) for _ in range(CONCURRENCY)))
    assert all(result == ARTICLES[1] for result in results)
    print(f"  -> database queries: {queries}\n")


async def main() -> None:
    await hammer(unprotected, "without coalescer")
    await hammer(get_article, "with @coalesce()")

    print("different arguments are different flights, as they should be")
    ARTICLES[2] = {"id": 2, "title": "Another article"}
    queries_before = queries
    await asyncio.gather(get_article(1), get_article(1), get_article(2), get_article(2))
    print(f"  -> database queries for 2 distinct articles: {queries - queries_before}\n")

    print("coalescing is not caching: sequential calls run again")
    queries_before = queries
    await get_article(1)
    await get_article(1)
    print(f"  -> database queries: {queries - queries_before}")
    print("  (pair it with a cache — see the README)")


if __name__ == "__main__":
    asyncio.run(main())
