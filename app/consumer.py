"""Consumer: забирает заказы из очереди и проводит оплату.

Отдельный процесс (сервис ``consumer`` в docker-compose) на том же образе,
что и API. Оплата имитируется паузой PAYMENT_DELAY_SEC (0,2 с).
Скорость одного consumer ≈ CONSUMER_PREFETCH / PAYMENT_DELAY_SEC,
то есть 10 / 0,2 = ~50 заказов в секунду.
"""
import asyncio
import json
import os
import socket

import asyncpg

import mq

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://shop:shop@postgres:5432/shop")
PAYMENT_DELAY = float(os.getenv("PAYMENT_DELAY_SEC", "0.2"))
PREFETCH = int(os.getenv("CONSUMER_PREFETCH", "10"))
# Лаб 7 (сделайте сами): через PgBouncer в режиме transaction кэш prepared statements
# нужно выключить (0), иначе ошибка «prepared statement ... does not exist»
STATEMENT_CACHE = int(os.getenv("DB_STATEMENT_CACHE_SIZE", "100"))
NAME = socket.gethostname()

_tasks = set()   # ссылки на запущенные задачи


async def handle(db, message):
    """Обрабатывает одно сообщение: «оплачивает» заказ и отмечает его в БД.

    Подтверждение (ack) уходит только после записи в БД: если процесс упадёт
    раньше, RabbitMQ отдаст сообщение снова, а идемпотентный UPDATE
    не даст обработать заказ дважды.

    Args:
        db: Пул соединений asyncpg с primary (через PgBouncer).
        message: Сообщение aio-pika с телом ``{"order_id": …}``.
    """
    # process(): успех — ack, исключение — сообщение вернётся в очередь
    async with message.process(requeue=True):
        order_id = json.loads(message.body)["order_id"]
        await asyncio.sleep(PAYMENT_DELAY)       # «медленная оплата»
        # Сделайте сами (лаб 5): идемпотентный UPDATE. Условие status = 'pending'
        # не даст повторному сообщению с тем же order_id что-то изменить:
        # уже обработанный заказ под условие не попадёт (UPDATE 0).
        await db.execute(
            """UPDATE orders SET status = 'processed', processed_at = now()
               WHERE id = $1 AND status = 'pending'""",
            order_id,
        )
        print(f"[{NAME}] заказ {order_id} обработан", flush=True)


async def safe_handle(db, message):
    """Вызывает handle и пишет ошибку в лог, не роняя весь consumer.

    Args:
        db: Пул соединений с БД.
        message: Сообщение из очереди.
    """
    try:
        await handle(db, message)
    except Exception as e:
        print(f"[{NAME}] ошибка: {e!r}", flush=True)


async def main():
    """Подключается к БД и очереди и бесконечно разбирает сообщения.

    ``prefetch_count`` ограничивает число неподтверждённых сообщений:
    больше PREFETCH заказов одновременно в работе не будет.
    """
    db =await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=PREFETCH,
                                   statement_cache_size=STATEMENT_CACHE)
    connection, channel, queue = await mq.connect()
    await channel.set_qos(prefetch_count=PREFETCH)
    print(f"[{NAME}] жду сообщения...", flush=True)

    async with queue.iterator() as it:
        async for message in it:
            # Каждое сообщение — в отдельной задаче, параллельно
            task = asyncio.create_task(safe_handle(db, message))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)


if __name__ == "__main__":
    asyncio.run(main())
