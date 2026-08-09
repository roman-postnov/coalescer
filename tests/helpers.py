from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass
class FakeDB:
    calls: int = 0
    queries: list[int] = field(default_factory=list)

    async def load(self, article_id: int, *, delay: float = 0.01) -> dict[str, int]:
        self.calls += 1
        self.queries.append(article_id)
        await asyncio.sleep(delay)
        return {"id": article_id}
