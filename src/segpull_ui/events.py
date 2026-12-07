"""A tiny thread-safe event fan-out used by the web UI's SSE endpoint."""

from __future__ import annotations

import queue
import threading
from typing import Any

Event = dict[str, Any]


class EventBus:
    """Fan out JSON-friendly events to any number of subscribers.

    Each subscriber owns a bounded queue.  Publishing never blocks and never
    fails because a browser tab stopped reading; the oldest pending event is
    dropped when a queue is full.
    """

    def __init__(self, max_queue: int = 256) -> None:
        """
        Create an empty bus with bounded per-subscriber queues.

        Args:
            max_queue (int, optional): 订阅队列的最大长度。English: maximum subscriber queue length. 默认：``256``；default: ``256``.
        """
        self._lock = threading.Lock()
        self._subscribers: dict[int, queue.Queue[Event]] = {}
        self._max_queue = max(1, int(max_queue))

    def subscribe(self) -> queue.Queue[Event]:
        """Register and return a new subscriber queue."""
        subscriber: queue.Queue[Event] = queue.Queue(maxsize=self._max_queue)
        with self._lock:
            self._subscribers[id(subscriber)] = subscriber
        return subscriber

    def unsubscribe(self, subscriber: queue.Queue[Event]) -> None:
        """
        Remove a subscriber; safe to call more than once.

        Args:
            subscriber (queue.Queue[Event]): 订阅者队列。English: subscriber queue.
        """
        with self._lock:
            self._subscribers.pop(id(subscriber), None)

    def publish(self, event: Event) -> None:
        """
        Deliver one event to every current subscriber without blocking.

        Args:
            event (Event): 事件对象。English: event object.
        """
        with self._lock:
            subscribers = list(self._subscribers.values())
        for subscriber in subscribers:
            try:
                subscriber.put_nowait(event)
            except queue.Full:
                try:
                    subscriber.get_nowait()
                except queue.Empty:
                    pass
                try:
                    subscriber.put_nowait(event)
                except queue.Full:
                    pass
