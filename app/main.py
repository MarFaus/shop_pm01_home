"""Мини-магазин: REST API на FastAPI.

Это один воркер приложения. В итоговой схеме таких воркеров три (app1–app3),
перед ними стоят балансировщик lb и edge-кэш. Что где лежит:

* товары и заказы — PostgreSQL (запись в primary, чтение с реплик, см. db.py);
* горячие ответы каталога — Redis Cluster (cache-aside, см. cache.py);
* оплата заказа — асинхронно через очередь RabbitMQ (см. mq.py и consumer.py);
* метрики для Prometheus — на /metrics.
"""
import os
import socket
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from redis.asyncio.cluster import RedisCluster

import mq
from cache import Cache
from db import Database

# --- Настройки из переменных окружения (адреса БД — в db.py) ---
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "1") == "1"

# Время жизни ключей, секунды
TTL_PRODUCT = 60
TTL_LIST = 30
TTL_TOP = 30

INSTANCE = os.getenv("INSTANCE_NAME") or socket.gethostname()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Открывает соединения при старте воркера и закрывает их при остановке.

    Всё, что дорого создавать на каждый запрос (пулы БД, клиент Redis,
    канал RabbitMQ), создаётся один раз и хранится в ``app.state``.

    Args:
        app: Экземпляр приложения FastAPI.

    Yields:
        None: Управление FastAPI на всё время работы воркера.
    """
    app.state.db = Database()
    await app.state.db.connect()
    # Достаточно ОДНОГО узла — остальные клиент узнает от него сам
    app.state.redis = RedisCluster.from_url(REDIS_URL, decode_responses=True)
    await app.state.redis.initialize()
    app.state.cache = Cache(app.state.redis, enabled=CACHE_ENABLED)
    app.state.mq_conn, app.state.mq_channel, _ = await mq.connect()
    yield
    # При остановке — закрываем соединения
    await app.state.mq_conn.close()
    await app.state.redis.aclose()
    await app.state.db.close()


app = FastAPI(title="Мини-магазин", lifespan=lifespan)


# --- Метрики для Prometheus (лаб 8) ---
REQUESTS = Counter("app_requests_total", "Количество HTTP-запросов",
                   ["method", "route", "status"])
LATENCY = Histogram("app_request_duration_seconds", "Время обработки запроса",
                    ["method", "route"],
                    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
CACHE_RESULTS = Counter("app_cache_total", "Попадания и промахи кэша", ["result"])


@app.middleware("http")
async def metrics_and_instance(request: Request, call_next):
    """Считает метрики каждого запроса и подписывает ответ именем воркера.

    Заголовок ``X-Instance`` показывает, какой из трёх воркеров ответил:
    по нему видно, как балансировщик раздаёт запросы.

    Args:
        request: Входящий HTTP-запрос.
        call_next: Следующий обработчик в цепочке FastAPI.

    Returns:
        Response: Ответ обработчика с добавленным заголовком ``X-Instance``.
    """
    start = time.perf_counter()
    response = await call_next(request)
    # Шаблон маршрута (/products/{product_id}), а не реальный путь —
    # иначе у метрики будут сотни тысяч вариантов меток
    route = request.scope.get("route")
    path = getattr(route, "path", "unknown")
    if path != "/metrics":
        LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
        REQUESTS.labels(request.method, path, str(response.status_code)).inc()
        if "X-Cache" in response.headers:
            CACHE_RESULTS.labels(response.headers["X-Cache"].lower()).inc()
    response.headers["X-Instance"] = INSTANCE
    return response


@app.get("/metrics", include_in_schema=False)
async def metrics():
    """Отдаёт метрики воркера в текстовом формате Prometheus.

    Returns:
        PlainTextResponse: Текущие значения всех счётчиков и гистограмм.
    """
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class OrderIn(BaseModel):
    """Тело запроса POST /orders.

    Pydantic сам проверяет значения: товар — положительный номер,
    количество — от 1 до 100. Иначе клиент получит 422.

    Attributes:
        product_id: Номер товара.
        quantity: Сколько штук купить (по умолчанию 1).
    """

    product_id: int = Field(gt=0)
    quantity: int = Field(default=1, gt=0, le=100)


@app.get("/")
async def index():
    """Короткий ответ «кто я»: имя сервиса и воркера.

    Returns:
        dict: ``service`` и ``instance``.
    """
    return {"service": "mini-shop", "instance": INSTANCE}


@app.get("/health")
async def health():
    """Проверка живости: primary, обе реплики и Redis отвечают.

    Если любой из них недоступен, запрос упадёт с ошибкой 500 —
    так сразу видно, что воркер не в порядке.

    Returns:
        dict: ``status: ok`` и имя воркера.
    """
    await app.state.db.write.fetchval("SELECT 1")
    for pool in app.state.db.reads:
        await pool.fetchval("SELECT 1")
    await app.state.redis.ping()
    return {"status": "ok", "instance": INSTANCE}


@app.get("/admin/cache-node/{product_id}")
async def cache_node(product_id: int):
    """Показывает, на каком узле Redis Cluster лежит ключ товара (лаба 4).

    Args:
        product_id: Номер товара; ключ кэша — ``product:{product_id}``.

    Returns:
        dict: Ключ, номер слота (0–16383), адрес узла и есть ли ключ в кэше.
    """
    key = f"product:{product_id}"
    rc = app.state.redis
    node = rc.get_node_from_key(key)
    return {
        "key": key,
        "hash_slot": rc.keyslot(key),
        "node": f"{node.host}:{node.port}",
        "cached": await rc.exists(key) == 1,
    }


# ВАЖНО: /products/search объявляем РАНЬШЕ /products/{product_id},
# иначе FastAPI сочтёт слово "search" номером товара.
@app.get("/products/search")
async def search_products(q: str = Query(min_length=2, max_length=50),
                          limit: int = Query(20, ge=1, le=100)):
    """Ищет товары по подстроке в названии.

    Без индекса это полный перебор 200 000 строк; в лабе 7 его ускоряет
    GIN-индекс по триграммам. Поиск не кэшируем: запросы почти всегда разные,
    попаданий в кэш почти не было бы.

    Args:
        q: Искомая подстрока, 2–50 символов.
        limit: Сколько товаров вернуть, 1–100.

    Returns:
        list[dict]: Найденные товары (id, name, price).
    """
    rows = await app.state.db.read.fetch(
        "SELECT id, name, price FROM products WHERE name ILIKE $1 LIMIT $2",
        f"%{q}%", limit,
    )
    return [dict(r) for r in rows]


@app.get("/products")
async def list_products(response: Response,
                        category_id: int = Query(1, ge=1),
                        limit: int = Query(20, ge=1, le=100),
                        offset: int = Query(0, ge=0, le=10000)):
    """Возвращает страницу товаров категории, сначала самые дорогие.

    Ответ кэшируется на 30 секунд. После заказа остаток в списке может
    отставать на это время — для витрины это допустимо, точный остаток
    проверяется при оформлении заказа.

    Args:
        response: Ответ, в который пишется заголовок ``X-Cache: HIT/MISS``.
        category_id: Номер категории (1–50).
        limit: Размер страницы, 1–100.
        offset: Сдвиг от начала списка, не больше 10 000.

    Returns:
        list[dict]: Товары (id, name, price, stock).
    """
    # Ключ зависит от ВСЕХ параметров: без offset вторая страница
    # отдавала бы из кэша первую
    key = f"products:cat:{category_id}:{limit}:{offset}"
    cached = await app.state.cache.get(key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached
    rows = await app.state.db.read.fetch(
        """SELECT id, name, price, stock FROM products
           WHERE category_id = $1
           ORDER BY price DESC
           LIMIT $2 OFFSET $3""",
        category_id, limit, offset,
    )
    data = [dict(r) for r in rows]
    await app.state.cache.set(key, data, TTL_LIST)
    response.headers["X-Cache"] = "MISS"
    return data


@app.get("/products/{product_id}")
async def get_product(product_id: int, response: Response):
    """Возвращает карточку товара по схеме cache-aside.

    Сначала ищем в Redis; если нет — читаем с реплики и кладём в кэш
    на 60 секунд. После заказа ключ удаляется (см. create_order).

    Args:
        product_id: Номер товара.
        response: Ответ, в который пишется заголовок ``X-Cache: HIT/MISS``.

    Returns:
        dict: Товар с названием категории.

    Raises:
        HTTPException: 404, если такого товара нет.
    """
    key = f"product:{product_id}"
    cached = await app.state.cache.get(key)          # 1. ищем в кэше
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    # $1 — параметр запроса. Никогда не вставляйте значения в SQL
    # через f-строки — это SQL-инъекция.
    row = await app.state.db.read.fetchrow(         # 2. читаем из БД (реплика)
        """SELECT p.id, p.name, p.description, p.price, p.stock, c.name AS category
           FROM products p JOIN categories c ON c.id = p.category_id
           WHERE p.id = $1""",
        product_id,
    )
    if row is None:
        raise HTTPException(404, "Товар не найден")

    data = dict(row)
    await app.state.cache.set(key, data, TTL_PRODUCT)  # 3. кладём в кэш
    response.headers["X-Cache"] = "MISS"
    return data


@app.get("/stats/top-products")
async def top_products(response: Response):
    """Топ-10 самых продаваемых товаров за последние 7 дней.

    Самый «тяжёлый» запрос магазина: агрегация по 500 000 заказов.
    Поэтому результат кэшируется на 30 секунд, а в лабе 7 для него
    добавлен индекс ``orders (created_at) INCLUDE (product_id, quantity)``.

    Args:
        response: Ответ, в который пишется заголовок ``X-Cache: HIT/MISS``.

    Returns:
        list[dict]: Товары (id, name) и количество проданных штук.
    """
    key = "stats:top-products"
    cached = await app.state.cache.get(key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached
    rows = await app.state.db.read.fetch(
        """SELECT p.id, p.name, t.sold
           FROM (SELECT product_id, sum(quantity) AS sold
                 FROM orders
                 WHERE created_at > now() - interval '7 days'
                 GROUP BY product_id
                 ORDER BY sold DESC
                 LIMIT 10) t
           JOIN products p ON p.id = t.product_id
           ORDER BY t.sold DESC"""
    )
    data = [dict(r) for r in rows]
    await app.state.cache.set(key, data, TTL_TOP)
    response.headers["X-Cache"] = "MISS"
    return data


@app.post("/orders", status_code=202)        # 202 Accepted — «принято в обработку»
async def create_order(order: OrderIn):
    """Принимает заказ: резервирует товар и ставит оплату в очередь.

    Покупатель не ждёт оплату (0,2 с): заказ сохраняется со статусом
    ``pending``, ответ уходит сразу, а оплату проводит consumer.

    Args:
        order: Номер товара и количество.

    Returns:
        dict: Созданный заказ со статусом ``pending`` (HTTP 202).

    Raises:
        HTTPException: 404 — товара нет; 409 — на складе меньше, чем просят.
    """
    async with app.state.db.write.acquire() as conn:
        async with conn.transaction():
            # FOR UPDATE блокирует строку: два покупателя не купят один товар
            product = await conn.fetchrow(
                "SELECT price, stock FROM products WHERE id = $1 FOR UPDATE",
                order.product_id,
            )
            if product is None:
                raise HTTPException(404, "Товар не найден")
            if product["stock"] < order.quantity:
                raise HTTPException(409, "Недостаточно товара на складе")
            await conn.execute(
                "UPDATE products SET stock = stock - $1 WHERE id = $2",
                order.quantity, order.product_id,
            )
            row = await conn.fetchrow(
                """INSERT INTO orders (product_id, quantity, total, status)
                   VALUES ($1, $2, $3, 'pending')
                   RETURNING id, product_id, quantity, total, status, created_at""",
                order.product_id, order.quantity, product["price"] * order.quantity,
            )
    # Публикуем ПОСЛЕ коммита: consumer должен найти заказ в БД
    await mq.publish(app.state.mq_channel, {"order_id": row["id"]})
    # Остаток товара изменился — удаляем устаревшую карточку
    await app.state.cache.delete(f"product:{order.product_id}")
    return dict(row)


# Сделайте сами (лаб 1): заказ по номеру. Образец — get_product.
@app.get("/orders/{order_id}")
async def get_order(order_id: int):
    """Возвращает заказ по номеру — по нему клиент следит за оплатой.

    Args:
        order_id: Номер заказа.

    Returns:
        dict: Заказ; ``status`` меняется с ``pending`` на ``processed``.

    Raises:
        HTTPException: 404, если заказа нет.
    """
    # Заказ читаем с primary: пользователь только что его создал,
    # а на реплике его может ещё не быть (read-your-writes)
    row = await app.state.db.write.fetchrow(
        """SELECT id, product_id, quantity, total, status, created_at, processed_at
           FROM orders
           WHERE id = $1""",
        order_id,
    )
    if row is None:
        raise HTTPException(404, "Заказ не найден")
    return dict(row)


@app.get("/admin/replication")
async def replication_status():
    """Показывает состояние реплик глазами primary (лаба 6).

    Returns:
        list[dict]: По строке на реплику: адрес, состояние (``streaming``),
        режим (``async``) и отставание в байтах и во времени.
    """
    rows = await app.state.db.write.fetch(
        """SELECT client_addr::text, state, sync_state,
                  pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) AS lag_bytes,
                  replay_lag::text
           FROM pg_stat_replication"""
    )
    return [dict(r) for r in rows]
