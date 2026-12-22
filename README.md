# rpp_lab6 — GraphQL-интерфейс сервиса доставки еды

FastAPI + Strawberry, PostgreSQL 16, SQLAlchemy 2.0 (asyncpg).

```
docker compose up -d --build --wait
docker compose run --rm api python -m app.seed   # 5 ресторанов, 50 блюд, 100 заказов
python scripts/count_sql.py                      # число SQL-запросов для запроса А
docker compose down -v
```

GraphiQL: http://localhost:8000/graphql
Без загрузчиков (задача 4.1): `$env:USE_DATALOADERS = "0"; docker compose up -d api`
