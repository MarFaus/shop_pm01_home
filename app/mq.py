"""Работа с RabbitMQ: подключение и публикация заказов.

API (producer) кладёт в очередь ``orders.process`` номер заказа,
consumer.py забирает его и проводит оплату. Модуль общий для обоих.
"""
import json
import os

import aio_pika

RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://shop:shop@rabbitmq:5672/")
ORDERS_QUEUE = "orders.process"


async def connect():
    """Подключается к RabbitMQ и объявляет очередь заказов.

    Объявление очереди идемпотентно: если она уже есть, ничего не меняется.
    Поэтому и API, и consumer могут стартовать в любом порядке.

    Returns:
        tuple: (соединение, канал, очередь) aio-pika.
    """
    # connect_robust сам переподключается, если RabbitMQ перезапустился
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel()
    # durable=True — очередь переживёт перезапуск RabbitMQ
    queue = await channel.declare_queue(ORDERS_QUEUE, durable=True)
    return connection, channel, queue


async def publish(channel, payload: dict):
    """Публикует сообщение в очередь заказов.

    Вызывать после коммита транзакции: consumer должен найти заказ в БД.

    Args:
        channel: Канал aio-pika из ``connect()``.
        payload: Данные сообщения, например ``{"order_id": 42}``.
    """
    message = aio_pika.Message(
        body=json.dumps(payload).encode(),
        content_type="application/json",
        # PERSISTENT — сообщение записывается на диск
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
    )
    await channel.default_exchange.publish(message, routing_key=ORDERS_QUEUE)
