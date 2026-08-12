"""The threaded stampede, before and after: python examples/threaded_articles.py

The callers already run in a thread pool. coalescer.sync only coordinates them;
it does not create any threads of its own.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from coalescer.sync import coalesce

ARTICLES: dict[int, dict[str, object]] = {
    1: {"id": 1, "title": "What a cache stampede looks like"},
}

CONCURRENCY = 100

queries = 0
queries_lock = threading.Lock()


def load_article_from_db(article_id: int) -> dict[str, object]:
    global queries
    with queries_lock:
        queries += 1
        serial = queries
    print(f"  select * from articles where id = {article_id}  (query #{serial})")
    time.sleep(0.1)
    return ARTICLES[article_id]


def unprotected(article_id: int) -> dict[str, object]:
    return load_article_from_db(article_id)


@coalesce()
def get_article(article_id: int) -> dict[str, object]:
    return load_article_from_db(article_id)


def read_together(fn: Callable[[int], dict[str, object]], article_ids: list[int]) -> list[dict[str, object]]:
    start = threading.Barrier(len(article_ids))

    def read(article_id: int) -> dict[str, object]:
        start.wait(timeout=5)
        return fn(article_id)

    with ThreadPoolExecutor(max_workers=len(article_ids)) as pool:
        return list(pool.map(read, article_ids))


def hammer(fn: Callable[[int], dict[str, object]], label: str) -> int:
    global queries
    queries = 0
    print(f"{label}: {CONCURRENCY} threaded readers of article 1")
    results = read_together(fn, [1] * CONCURRENCY)
    assert all(result == ARTICLES[1] for result in results)
    print(f"  -> database queries: {queries}\n")
    return queries


def main() -> None:
    assert hammer(unprotected, "without coalescer.sync") == CONCURRENCY
    assert hammer(get_article, "with coalescer.sync @coalesce()") == 1

    print("different arguments are different flights, as they should be")
    ARTICLES[2] = {"id": 2, "title": "Another article"}
    queries_before = queries
    results = read_together(get_article, [1, 1, 2, 2])
    assert [result["id"] for result in results] == [1, 1, 2, 2]
    distinct_queries = queries - queries_before
    assert distinct_queries == 2
    print(f"  -> database queries for 2 distinct articles: {distinct_queries}\n")

    print("coalescing is not caching: sequential calls run again")
    queries_before = queries
    get_article(1)
    get_article(1)
    sequential_queries = queries - queries_before
    assert sequential_queries == 2
    print(f"  -> database queries: {sequential_queries}")
    print("  (pair it with a cache — see the README)")


if __name__ == "__main__":
    main()
