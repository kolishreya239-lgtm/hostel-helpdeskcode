"""Lightweight in-process event broadcaster for real-time Server-Sent Events (SSE)."""

from __future__ import annotations

import json
import queue
import threading
from dataclasses import dataclass


@dataclass
class Subscriber:
    user_id: int
    role: str
    q: queue.Queue


class EventBroker:
    """Thread-safe pub/sub broker scoping real-time events strictly by role and owner."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[Subscriber] = []

    def subscribe(self, user_id: int, role: str) -> Subscriber:
        sub = Subscriber(user_id=user_id, role=role, q=queue.Queue(maxsize=50))
        with self._lock:
            self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)

    def publish(
        self,
        event_type: str,
        tracking_number: str,
        student_id: int,
        payload: dict | None = None,
    ) -> None:
        """Broadcast an update only to staff and the owning student."""
        data = {
            "type": event_type,
            "tracking_number": tracking_number,
            **(payload or {}),
        }
        serialized = f"event: request_update\ndata: {json.dumps(data)}\n\n"

        with self._lock:
            targets = [
                sub
                for sub in self._subscribers
                if sub.role == "staff" or sub.user_id == student_id
            ]

        for sub in targets:
            try:
                sub.q.put_nowait(serialized)
            except queue.Full:
                # Drop oldest if slow consumer
                try:
                    sub.q.get_nowait()
                    sub.q.put_nowait(serialized)
                except queue.Empty:
                    pass


broker = EventBroker()
