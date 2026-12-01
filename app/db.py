"""Пул записи (primary) и пулы чтения (реплики).

Запись и чтение «свежих» данных идут в primary (``db.write``),
каталог читается с реплик по очереди (``db.read``). Адреса берутся
из переменных окружения; с лабы 7 все они указывают на PgBouncer.

Ограничение (вопрос 4 лабы 6): упавшая реплика не пропускается —
каждый второй запрос чтения попадёт на неё и завершится ошибкой.
"""
import itertools
import os

import asyncpg

WRITE_URL = os.getenv("DATABASE_URL", "postgresql://shop:shop@pg-primary:5432/shop")
# Список реплик через запятую; если не задан — читаем с primary
READ_URLS = [u.strip() for u in os.getenv("DATABASE_READ_URLS", WRITE_URL).split(",") if u.strip()]
POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))
# Понадобится в лабораторной 7 (PgBouncer)
STATEMENT_CACHE = int(os.getenv("DB_STATEMENT_CACHE_SIZE", "100"))


class Database:
    """Набор пулов соединений asyncpg: один на запись и по одному на реплику.

    Attributes:
        write: Пул соединений с primary.
        reads: Пулы соединений с репликами.
    """

    async def connect(self):
        """Создаёт все пулы. Вызывается один раз при старте воркера."""
        self.write = await self._pool(WRITE_URL)
        self.reads = [await self._pool(u) for u in READ_URLS]
        self._rr = itertools.cycle(self.reads)   # по кругу

    async def _pool(self, url):
        """Создаёт пул соединений к одной базе.

        Args:
            url: Строка подключения ``postgresql://…``.

        Returns:
            asyncpg.Pool: Пул от 1 до DB_POOL_MAX соединений.
        """
        return await asyncpg.create_pool(
            url, min_size=1, max_size=POOL_MAX, statement_cache_size=STATEMENT_CACHE,
        )

    @property
    def read(self):
        """Следующая реплика по кругу (round-robin).

        Returns:
            asyncpg.Pool: Пул очередной реплики.
        """
        return next(self._rr)

    async def close(self):
        """Закрывает все пулы при остановке воркера."""
        await self.write.close()
        for p in self.reads:
            await p.close()
