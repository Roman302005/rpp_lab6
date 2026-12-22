"""Таблицы PostgreSQL и функции чтения (SQLAlchemy Core, asyncpg)."""
import enum
import os

from sqlalchemy import (
    Column, DateTime, Enum, ForeignKey, Integer, MetaData, Numeric, String,
    Table, func, select,
)
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import create_async_engine


class OrderStatus(enum.Enum):
    CREATED = "CREATED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


metadata = MetaData()
MONEY = Numeric(10, 2)

restaurants = Table(
    "restaurants", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(100), nullable=False),
    Column("address", String(200), nullable=False),
)

dishes = Table(
    "dishes", metadata,
    Column("id", Integer, primary_key=True),
    Column("restaurant_id", ForeignKey("restaurants.id"), nullable=False, index=True),
    Column("name", String(100), nullable=False),
    Column("price", MONEY, nullable=False),
)

orders = Table(
    "orders", metadata,
    Column("id", Integer, primary_key=True),
    Column("restaurant_id", ForeignKey("restaurants.id"), nullable=False),
    Column("customer_name", String(100), nullable=False),
    Column("delivery_address", String(200), nullable=False),
    Column("status", Enum(OrderStatus, name="order_status"), nullable=False),
    Column("cancel_reason", String(200)),
    Column("total", MONEY, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False,
           server_default=func.now()),
)

order_items = Table(
    "order_items", metadata,
    Column("order_id", ForeignKey("orders.id"), primary_key=True),
    Column("dish_id", ForeignKey("dishes.id"), primary_key=True),
    Column("quantity", Integer, nullable=False),
    Column("price", MONEY, nullable=False),     # цена порции при оформлении
)

engine = create_async_engine(os.environ["DATABASE_URL"], echo=True)


async def create_tables() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all)


async def _one(statement) -> Row | None:
    async with engine.connect() as conn:
        return (await conn.execute(statement)).first()


async def _all(statement) -> list[Row]:
    async with engine.connect() as conn:
        return list(await conn.execute(statement))


# --- чтение по одному идентификатору ---

async def get_restaurant(id: int) -> Row | None:
    return await _one(select(restaurants).where(restaurants.c.id == id))


async def get_dish(id: int) -> Row | None:
    return await _one(select(dishes).where(dishes.c.id == id))


async def get_order(id: int) -> Row | None:
    return await _one(select(orders).where(orders.c.id == id))


async def get_items(order_id: int) -> list[Row]:
    return await _all(
        select(order_items)
        .where(order_items.c.order_id == order_id)
        .order_by(order_items.c.dish_id)
    )


async def list_dishes(restaurant_id: int) -> list[Row]:
    return await _all(
        select(dishes)
        .where(dishes.c.restaurant_id == restaurant_id)
        .order_by(dishes.c.id)
    )


# --- чтение по списку идентификаторов (для загрузчиков) ---

async def get_restaurants(ids: list[int]) -> dict[int, Row]:
    rows = await _all(select(restaurants).where(restaurants.c.id.in_(ids)))
    return {row.id: row for row in rows}


async def get_dishes(ids: list[int]) -> dict[int, Row]:
    rows = await _all(select(dishes).where(dishes.c.id.in_(ids)))
    return {row.id: row for row in rows}


async def get_items_by_orders(order_ids: list[int]) -> dict[int, list[Row]]:
    rows = await _all(
        select(order_items)
        .where(order_items.c.order_id.in_(order_ids))
        .order_by(order_items.c.order_id, order_items.c.dish_id)
    )
    result: dict[int, list[Row]] = {}
    for row in rows:
        result.setdefault(row.order_id, []).append(row)
    return result


async def list_orders(status: OrderStatus | None = None) -> list[Row]:
    query = select(orders).order_by(orders.c.created_at.desc(), orders.c.id.desc())
    if status is not None:
        query = query.where(orders.c.status == status)
    return await _all(query)


async def list_restaurants() -> list[Row]:
    return await _all(select(restaurants).order_by(restaurants.c.id))
