"""Кэш в Redis по схеме Cache-Aside.

Приложение само управляет кэшем: ищет ключ, при промахе читает из БД
и кладёт ответ с TTL, при изменении данных удаляет ключ.
Главное правило модуля: кэш — ускоритель, а не хранилище. Любая ошибка
Redis проглатывается, и магазин продолжает работать напрямую с базой.
"""
import json
from datetime import date, datetime
from decimal import Decimal


def _default(obj):
    """Переводит в JSON типы, которые возвращает asyncpg.

    Цена приходит как Decimal, даты — как datetime; стандартный json их не знает.

    Args:
        obj: Значение, которое json не смог сериализовать сам.

    Returns:
        float | str: Число для Decimal, строка ISO 8601 для дат.

    Raises:
        TypeError: Для любого другого типа — чтобы ошибка не прошла молча.
    """
    # json не умеет сериализовать Decimal и datetime — помогаем ему
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Не могу сериализовать {type(obj)}")


class Cache:
    """Тонкая обёртка над клиентом Redis: JSON внутри, без исключений снаружи.

    Attributes:
        r: Клиент Redis или Redis Cluster (redis.asyncio).
        enabled: False — кэш выключен (CACHE_ENABLED=0), все методы ничего не делают.
            Так удобно сравнивать замеры «с кэшем» и «без кэша».
    """

    def __init__(self, client, enabled: bool = True):
        """Запоминает клиент и флаг включения.

        Args:
            client: Клиент Redis/RedisCluster.
            enabled: Включён ли кэш.
        """
        self.r = client
        self.enabled = enabled

    async def get(self, key: str):
        """Читает значение из кэша.

        Args:
            key: Ключ, например ``product:42``.

        Returns:
            Any | None: Разобранный JSON или None, если ключа нет,
            кэш выключен или Redis недоступен (это промах — идём в БД).
        """
        if not self.enabled:
            return None
        try:
            raw = await self.r.get(key)
        except Exception:
            return None            # Redis недоступен — работаем без кэша
        return json.loads(raw) if raw is not None else None

    async def set(self, key: str, value, ttl: int):
        """Кладёт значение в кэш на ``ttl`` секунд.

        Ошибка записи не страшна: в худшем случае следующий запрос снова сходит в БД.

        Args:
            key: Ключ.
            value: Любое значение, которое можно сериализовать в JSON.
            ttl: Время жизни ключа, секунды.
        """
        if not self.enabled:
            return
        try:
            await self.r.set(key, json.dumps(value, default=_default), ex=ttl)
        except Exception:
            pass

    async def delete(self, *keys: str):
        """Удаляет ключи — инвалидация после изменения данных.

        Args:
            *keys: Один или несколько ключей.
        """
        if not self.enabled:
            return
        try:
            for k in keys:         # по одному: важно для Redis Cluster (лабораторная 4)
                await self.r.delete(k)
        except Exception:
            pass
