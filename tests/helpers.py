from __future__ import annotations

import asyncio
import threading
import time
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


class SyncCalls:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.count = 0
        self.arguments: list[int] = []

    def load(self, article_id: int, *, delay: float = 0.02) -> dict[str, int]:
        with self._lock:
            self.count += 1
            self.arguments.append(article_id)
        time.sleep(delay)
        return {"id": article_id}
