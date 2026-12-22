"""Бизнес-операции с заказами. Модуль не зависит от GraphQL."""
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Row

from app import db, events
from app.db import OrderStatus

MAX_ITEMS = 10
MAX_PORTIONS = 20
REASON_LENGTH = range(3, 201)          # от 3 до 200 символов

# событие -> (в какое состояние переводит, из каких состояний разрешено)
TRANSITIONS: dict[str, tuple[OrderStatus, tuple[OrderStatus, ...]]] = {
    "accept":         (OrderStatus.ACCEPTED,  (OrderStatus.CREATED,)),
    "mark_ready":     (OrderStatus.READY,     (OrderStatus.ACCEPTED,)),
    "mark_delivered": (OrderStatus.DELIVERED, (OrderStatus.READY,)),
    "cancel":         (OrderStatus.CANCELLED, (OrderStatus.CREATED, OrderStatus.ACCEPTED)),
}


class NotFound(Exception):
    """Ресторан, блюдо или заказ не существует."""


class TransitionNotAllowed(Exception):
    """Событие недопустимо в текущем состоянии заказа."""


class OrderValidationError(Exception):
    """Нарушено правило оформления заказа или неверная причина отмены."""


class Position(NamedTuple):
    dish_id: int
    quantity: int


def is_transition(old: OrderStatus, new: OrderStatus) -> bool:
    """Есть ли в таблице переходов переход old -> new."""
    return any(new == target and old in sources
               for target, sources in TRANSITIONS.values())


def _check_positions(positions: list[Position]) -> None:
    if not 1 <= len(positions) <= MAX_ITEMS:
        raise OrderValidationError(f"Заказ должен содержать от 1 до {MAX_ITEMS} позиций")
    for position in positions:
        if not 1 <= position.quantity <= MAX_PORTIONS:
            raise OrderValidationError(
                f"Недопустимое количество порций: {position.quantity} (разрешено 1–{MAX_PORTIONS})")
    if len({p.dish_id for p in positions}) < len(positions):
        raise OrderValidationError("Одно блюдо указано в заказе несколько раз")


async def create_order(restaurant_id: int, customer_name: str,
                       delivery_address: str, positions: list[Position]) -> Row:
    if not customer_name.strip():
        raise OrderValidationError("Не указано имя клиента")
    if not delivery_address.strip():
        raise OrderValidationError("Не указан адрес доставки")
    _check_positions(positions)

    async with db.engine.begin() as conn:            # одна транзакция на заказ и позиции
        restaurant = (await conn.execute(
            select(db.restaurants.c.id).where(db.restaurants.c.id == restaurant_id))).first()
        if restaurant is None:
            raise NotFound(f"Ресторан {restaurant_id} не найден")

        menu = {row.id: row for row in await conn.execute(
            select(db.dishes).where(db.dishes.c.id.in_([p.dish_id for p in positions])))}
        for position in positions:
            dish = menu.get(position.dish_id)
            if dish is None:
                raise NotFound(f"Блюдо {position.dish_id} не найдено")
            if dish.restaurant_id != restaurant_id:
                raise OrderValidationError(
                    f"Блюдо «{dish.name}» не входит в меню ресторана {restaurant_id}")

        total = sum((menu[p.dish_id].price * p.quantity for p in positions), Decimal("0"))
        order = (await conn.execute(
            insert(db.orders).values(
                restaurant_id=restaurant_id,
                customer_name=customer_name.strip(),
                delivery_address=delivery_address.strip(),
                status=OrderStatus.CREATED,
                total=total,
            ).returning(*db.orders.c))).one()
        await conn.execute(insert(db.order_items), [
            {"order_id": order.id, "dish_id": p.dish_id,
             "quantity": p.quantity, "price": menu[p.dish_id].price}
            for p in positions
        ])

    events.publish(events.OrderStatusChanged(order.id, order.status))   # после COMMIT
    return order


async def _apply(order_id: int, event: str, reason: str | None = None) -> Row:
    target, sources = TRANSITIONS[event]
    async with db.engine.begin() as conn:
        # Состояние проверяется и меняется одним UPDATE: два параллельных
        # события не могут оба перевести заказ из одного и того же состояния.
        order = (await conn.execute(
            update(db.orders)
            .where(db.orders.c.id == order_id, db.orders.c.status.in_(sources))
            .values(status=target, cancel_reason=reason)
            .returning(*db.orders.c))).first()
        if order is None:
            current = (await conn.execute(
                select(db.orders.c.status).where(db.orders.c.id == order_id))).scalar()
            if current is None:
                raise NotFound(f"Заказ {order_id} не найден")
            raise TransitionNotAllowed(f"Событие {event} недопустимо в состоянии {current.value}")

    events.publish(events.OrderStatusChanged(order.id, order.status))
    return order


async def accept(order_id: int) -> Row:
    return await _apply(order_id, "accept")


async def mark_ready(order_id: int) -> Row:
    return await _apply(order_id, "mark_ready")


async def mark_delivered(order_id: int) -> Row:
    return await _apply(order_id, "mark_delivered")


async def cancel(order_id: int, reason: str) -> Row:
    reason = reason.strip()
    if len(reason) not in REASON_LENGTH:
        raise OrderValidationError("Причина отмены должна быть длиной от 3 до 200 символов")
    return await _apply(order_id, "cancel", reason)
