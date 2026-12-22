"""Схема GraphQL: типы, запросы, мутации и подписка."""
import logging
import os
from collections.abc import AsyncGenerator
from datetime import datetime
from decimal import Decimal

import strawberry
from graphql import GraphQLError
from strawberry.dataloader import DataLoader
from strawberry.types import Info

from app import db, events, services

log = logging.getLogger(__name__)

OrderStatus = strawberry.enum(db.OrderStatus)
FINAL_STATES = {db.OrderStatus.DELIVERED, db.OrderStatus.CANCELLED}
# 0 – связанные поля читаются по одному идентификатору (задача 4.1)
USE_LOADERS = os.getenv("USE_DATALOADERS", "1") != "0"

ERROR_CODES = {
    services.NotFound: "NOT_FOUND",
    services.TransitionNotAllowed: "TRANSITION_NOT_ALLOWED",
    services.OrderValidationError: "VALIDATION_ERROR",
}


def to_graphql_error(exc: Exception) -> GraphQLError:
    code = ERROR_CODES.get(type(exc))
    if code is None:
        log.exception("Ошибка при выполнении операции", exc_info=exc)
        return GraphQLError("Internal error", extensions={"code": "INTERNAL_ERROR"})
    return GraphQLError(str(exc), extensions={"code": code})


async def call(operation):
    """Выполняет операцию services и заменяет исключение ошибкой GraphQL."""
    try:
        return await operation
    except Exception as exc:
        raise to_graphql_error(exc) from exc


def int_id(value: strawberry.ID, what: str) -> int:
    """ID из запроса -> целый ключ таблицы (INTEGER PostgreSQL)."""
    if value.isdigit() and 0 < int(value) < 2**31:
        return int(value)
    raise services.NotFound(f"{what} {value} не найден")


# --- загрузчики ---

async def load_restaurants(ids: list[int]) -> list:
    found = await db.get_restaurants(ids)
    return [found.get(i) for i in ids]


async def load_dishes(ids: list[int]) -> list:
    found = await db.get_dishes(ids)
    return [found.get(i) for i in ids]


async def load_items(order_ids: list[int]) -> list[list]:
    found = await db.get_items_by_orders(order_ids)
    return [found.get(i, []) for i in order_ids]


async def get_context() -> dict:
    # вызывается для каждого GraphQL-запроса: у каждого запроса свой кэш
    return {
        "restaurants": DataLoader(load_fn=load_restaurants),
        "dishes": DataLoader(load_fn=load_dishes),
        "items": DataLoader(load_fn=load_items),
    }


async def fetch(info: Info, loader: str, key: int, read_one):
    if USE_LOADERS:
        return await info.context[loader].load(key)
    return await read_one(key)


# --- типы ---

@strawberry.type
class Restaurant:
    id: strawberry.ID
    name: str
    address: str

    @strawberry.field
    async def dishes(self) -> list["Dish"]:
        return [Dish.from_row(row) for row in await db.list_dishes(int(self.id))]

    @staticmethod
    def from_row(row) -> "Restaurant":
        return Restaurant(id=strawberry.ID(str(row.id)), name=row.name, address=row.address)


async def restaurant_of(info: Info, restaurant_id: int) -> Restaurant:
    row = await fetch(info, "restaurants", restaurant_id, db.get_restaurant)
    return Restaurant.from_row(row)


@strawberry.type
class Dish:
    id: strawberry.ID
    name: str
    price: Decimal
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> Restaurant:
        return await restaurant_of(info, self.restaurant_id)

    @staticmethod
    def from_row(row) -> "Dish":
        return Dish(id=strawberry.ID(str(row.id)), name=row.name, price=row.price,
                    restaurant_id=row.restaurant_id)


@strawberry.type
class OrderItem:
    quantity: int
    price: Decimal
    dish_id: strawberry.Private[int]

    @strawberry.field
    def amount(self) -> Decimal:
        return self.price * self.quantity

    @strawberry.field
    async def dish(self, info: Info) -> Dish:
        return Dish.from_row(await fetch(info, "dishes", self.dish_id, db.get_dish))


@strawberry.type
class Order:
    id: strawberry.ID
    status: OrderStatus
    total: Decimal
    created_at: datetime
    customer_name: str
    delivery_address: str
    cancel_reason: str | None
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> Restaurant:
        return await restaurant_of(info, self.restaurant_id)

    @strawberry.field
    async def items(self, info: Info) -> list[OrderItem]:
        rows = await fetch(info, "items", int(self.id), db.get_items)
        return [OrderItem(quantity=r.quantity, price=r.price, dish_id=r.dish_id) for r in rows]

    @staticmethod
    def from_row(row) -> "Order":
        return Order(
            id=strawberry.ID(str(row.id)),
            status=row.status,
            total=row.total,
            created_at=row.created_at,
            customer_name=row.customer_name,
            delivery_address=row.delivery_address,
            cancel_reason=row.cancel_reason,
            restaurant_id=row.restaurant_id,
        )


# --- запросы и мутации ---

@strawberry.input
class CreateOrderItemInput:
    dish_id: strawberry.ID
    quantity: int


@strawberry.input
class CreateOrderInput:
    restaurant_id: strawberry.ID
    customer_name: str
    delivery_address: str
    items: list[CreateOrderItemInput]


@strawberry.type
class Query:
    @strawberry.field
    async def order(self, id: strawberry.ID) -> Order | None:
        try:
            row = await db.get_order(int_id(id, "Заказ"))
        except services.NotFound:
            return None                  # некорректный идентификатор – заказа нет
        return Order.from_row(row) if row else None

    @strawberry.field
    async def orders(self, status: OrderStatus | None = None) -> list[Order]:
        return [Order.from_row(row) for row in await db.list_orders(status)]

    @strawberry.field
    async def restaurants(self) -> list[Restaurant]:
        return [Restaurant.from_row(row) for row in await db.list_restaurants()]


async def create(data: CreateOrderInput):
    positions = [services.Position(int_id(item.dish_id, "Блюдо"), item.quantity)
                 for item in data.items]
    return await services.create_order(int_id(data.restaurant_id, "Ресторан"),
                                       data.customer_name, data.delivery_address, positions)


async def change(operation, id: strawberry.ID, *args):
    return await operation(int_id(id, "Заказ"), *args)


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_order(self, input: CreateOrderInput) -> Order | None:
        return Order.from_row(await call(create(input)))

    @strawberry.mutation
    async def accept_order(self, id: strawberry.ID) -> Order | None:
        return Order.from_row(await call(change(services.accept, id)))

    @strawberry.mutation
    async def mark_order_ready(self, id: strawberry.ID) -> Order | None:
        return Order.from_row(await call(change(services.mark_ready, id)))

    @strawberry.mutation
    async def mark_order_delivered(self, id: strawberry.ID) -> Order | None:
        return Order.from_row(await call(change(services.mark_delivered, id)))

    @strawberry.mutation
    async def cancel_order(self, id: strawberry.ID, reason: str) -> Order | None:
        return Order.from_row(await call(change(services.cancel, id, reason)))


# --- подписка ---

@strawberry.type
class Subscription:
    @strawberry.subscription
    async def order_status_changed(self, order_id: strawberry.ID) -> AsyncGenerator[Order, None]:
        try:
            order_key = int_id(order_id, "Заказ")
        except services.NotFound as exc:
            raise to_graphql_error(exc) from exc
        queue = events.subscribe(order_key)          # до чтения текущего состояния
        try:
            row = await db.get_order(order_key)
            if row is None:
                raise to_graphql_error(services.NotFound(f"Заказ {order_key} не найден"))
            status = row.status
            yield Order.from_row(row)
            while status not in FINAL_STATES:
                event = await queue.get()
                if not services.is_transition(status, event.status):
                    continue                         # уже отправлено при подключении
                status = event.status
                order = Order.from_row(await db.get_order(order_key))
                order.status = status                # состояние из события
                if status != db.OrderStatus.CANCELLED:
                    order.cancel_reason = None
                yield order
        finally:
            events.unsubscribe(order_key, queue)


schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
