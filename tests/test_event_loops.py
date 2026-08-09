from __future__ import annotations

import asyncio

from coalescer import Coalescer, coalesce

GROUP = Coalescer()


async def _work() -> str:
    await asyncio.sleep(0.01)
    return "done"


@coalesce()
async def _decorated() -> str:
    await asyncio.sleep(0.01)
    return "done"


def test_group_is_reusable_across_event_loops() -> None:
    async def scenario() -> list[str]:
        results: list[str] = await asyncio.gather(*(GROUP.do("k", _work) for _ in range(5)))
        return results

    assert asyncio.run(scenario()) == ["done"] * 5
    assert asyncio.run(scenario()) == ["done"] * 5
    assert len(GROUP) == 0


def test_decorated_function_is_reusable_across_event_loops() -> None:
    async def scenario() -> list[str]:
        results: list[str] = await asyncio.gather(*(_decorated() for _ in range(5)))
        return results

    assert asyncio.run(scenario()) == ["done"] * 5
    assert asyncio.run(scenario()) == ["done"] * 5
