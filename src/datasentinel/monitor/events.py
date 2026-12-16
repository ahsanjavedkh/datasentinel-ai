"""In-process event bus for live dashboard updates (Server-Sent Events).

The monitor publishes small events (run started/finished, issue new/resolved);
each open dashboard holds one subscription queue. Slow subscribers drop events
instead of blocking checks: the dashboard reloads its data on every event anyway.
"""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator
from typing import Any

from datasentinel.monitor.store import iso, utcnow

MAX_QUEUED = 200
KEEPALIVE_SECONDS = 15.0


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=MAX_QUEUED)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event_type: str, **data: Any) -> dict[str, Any]:
        event = {"type": event_type, "at": iso(utcnow()), **data}
        with self._lock:
            targets = list(self._subscribers)
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass
        return event


def sse_format(event: dict[str, Any]) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"


def event_stream(bus: EventBus, *, keepalive: float = KEEPALIVE_SECONDS,
                 limit: int | None = None) -> Iterator[str]:
    """Yield SSE text for one subscriber; a comment line keeps idle connections open."""
    q = bus.subscribe()
    sent = 0
    try:
        yield sse_format(bus.publish("hello", subscribers=bus.subscriber_count))
        while limit is None or sent < limit:
            try:
                event = q.get(timeout=keepalive)
            except queue.Empty:
                yield ": keepalive\n\n"
                continue
            if event["type"] == "hello":
                continue
            yield sse_format(event)
            sent += 1
    finally:
        bus.unsubscribe(q)
