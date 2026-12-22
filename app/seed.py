"""Заполнение базы: python -m app.seed"""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, insert, select

from app import db
from app.db import OrderStatus

RESTAURANTS = [
    ("Сибирские пельмени", "ул. Кирова, 44", [
        ("Пельмени сибирские", "390.00"), ("Вареники с картофелем", "320.00"),
        ("Манты", "450.00"), ("Хинкали", "480.00"), ("Пельмени с олениной", "560.00"),
        ("Солянка", "340.00"), ("Уха", "360.00"), ("Морс клюквенный", "150.00"),
        ("Сырники", "290.00"), ("Блины с вареньем", "250.00")]),
    ("Napoli", "ул. Фрунзе, 5", [
        ("Пицца Четыре сыра", "690.00"), ("Пицца Дьябола", "720.00"),
        ("Кальцоне", "610.00"), ("Паста карбонара", "540.00"), ("Лазанья", "580.00"),
        ("Ризотто с грибами", "560.00"), ("Брускетта", "310.00"),
        ("Салат Капрезе", "420.00"), ("Тирамису", "380.00"), ("Лимонад", "190.00")]),
    ("Токио Сити", "ул. Гоголя, 15", [
        ("Ролл Филадельфия", "650.00"), ("Ролл Калифорния", "590.00"),
        ("Суп мисо", "240.00"), ("Том ям", "520.00"), ("Вок с говядиной", "560.00"),
        ("Гёдза", "380.00"), ("Онигири", "210.00"), ("Салат чука", "290.00"),
        ("Моти", "260.00"), ("Зелёный чай", "120.00")]),
    ("Шаурма №1", "пр. Карла Маркса, 3", [
        ("Шаурма классическая", "280.00"), ("Шаурма сырная", "320.00"),
        ("Фалафель в пите", "260.00"), ("Люля-кебаб", "410.00"), ("Хачапури", "390.00"),
        ("Картофель по-деревенски", "180.00"), ("Салат овощной", "210.00"),
        ("Хумус", "230.00"), ("Пахлава", "170.00"), ("Айран", "110.00")]),
    ("Green Bowl", "ул. Мичурина, 21", [
        ("Боул с лососем", "610.00"), ("Боул с курицей", "490.00"),
        ("Боул с тофу", "450.00"), ("Салат Цезарь", "430.00"), ("Крем-суп тыквенный", "330.00"),
        ("Сэндвич с индейкой", "370.00"), ("Смузи ягодный", "270.00"),
        ("Гранола", "260.00"), ("Чизкейк", "320.00"), ("Морс облепиховый", "160.00")]),
]

CUSTOMERS = ["Роман", "Дарья", "Кирилл", "Полина", "Артём", "Ксения", "Егор"]
STREETS = ["ул. Ватутина", "ул. Римского-Корсакова", "ул. Титова", "ул. Блюхера"]
CANCEL_REASONS = ["Долгое ожидание", "Ошибся адресом", "Передумал заказывать",
                  "Заказал в другом месте"]
STATUSES = list(OrderStatus)           # CREATED, ACCEPTED, READY, DELIVERED, CANCELLED


async def seed() -> None:
    await db.create_tables()
    async with db.engine.begin() as conn:
        if await conn.scalar(select(func.count()).select_from(db.restaurants)):
            print("Данные уже загружены, повторное заполнение не выполняется")
            return

        menus = []
        for name, address, dishes in RESTAURANTS:
            restaurant_id = await conn.scalar(
                insert(db.restaurants).values(name=name, address=address)
                .returning(db.restaurants.c.id))
            rows = await conn.execute(
                insert(db.dishes).returning(db.dishes.c.id, db.dishes.c.price),
                [{"restaurant_id": restaurant_id, "name": dish, "price": Decimal(price)}
                 for dish, price in dishes])
            menus.append((restaurant_id, rows.all()))

        start = datetime.now(timezone.utc) - timedelta(days=2)
        for i in range(100):
            status = STATUSES[i % 5]                         # по 20 заказов в каждом состоянии
            restaurant_id, menu = menus[(i // 5) % 5]         # все состояния у каждого ресторана
            count = 1 + (i // 5) % 3                          # 1–3 позиции
            chosen = [menu[(i * 3 + k) % 10] for k in range(count)]
            items = [(dish, 1 + (i + k) % 4) for k, dish in enumerate(chosen)]
            order_id = await conn.scalar(
                insert(db.orders).values(
                    restaurant_id=restaurant_id,
                    customer_name=CUSTOMERS[i % len(CUSTOMERS)],
                    delivery_address=f"{STREETS[i % len(STREETS)]}, {10 + i}",
                    status=status,
                    cancel_reason=CANCEL_REASONS[i % 4] if status is OrderStatus.CANCELLED else None,
                    total=sum(dish.price * quantity for dish, quantity in items),
                    created_at=start + timedelta(minutes=25 * i),
                ).returning(db.orders.c.id))
            await conn.execute(insert(db.order_items), [
                {"order_id": order_id, "dish_id": dish.id, "quantity": quantity, "price": dish.price}
                for dish, quantity in items])

    print("Добавлено: ресторанов – 5, блюд – 50, заказов – 100")


async def main() -> None:
    try:
        await seed()
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
