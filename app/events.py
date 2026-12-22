"""Передача событий подписчикам внутри одного процесса."""
import asyncio
from dataclasses import dataclass

from app.db import OrderStatus


@dataclass(frozen=True)
class OrderStatusChanged:
    order_id: int
    status: OrderStatus


# заказ -> очереди подключённых к нему подписчиков
_subscribers: dict[int, list[asyncio.Queue]] = {}


def subscribe(order_id: int) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(order_id, []).append(queue)
    return queue


def unsubscribe(order_id: int, queue: asyncio.Queue) -> None:
    queues = _subscribers.get(order_id, [])
    if queue in queues:
        queues.remove(queue)
    if not queues:
        _subscribers.pop(order_id, None)


def publish(event: OrderStatusChanged) -> None:
    for queue in list(_subscribers.get(event.order_id, [])):
        queue.put_nowait(event)
