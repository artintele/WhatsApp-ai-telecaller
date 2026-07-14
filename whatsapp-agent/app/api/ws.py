"""In-process pub/sub hub for live operator-dashboard updates.

Each WebSocket connection gets a queue; ``publish`` fans an event out to every
connected client. Single-process only (fine for the internal dashboard); a
multi-process deployment would back this with Redis pub/sub.

Phase: 4.
"""

from __future__ import annotations

import asyncio
from typing import Any


class ConnectionManager:
    def __init__(self) -> None:
        self._queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._queues.discard(queue)

    async def publish(self, event_type: str, payload: Any) -> None:
        event = {"type": event_type, "payload": payload}
        for queue in list(self._queues):
            await queue.put(event)

    @property
    def connections(self) -> int:
        return len(self._queues)


# Process-wide singleton.
hub = ConnectionManager()
