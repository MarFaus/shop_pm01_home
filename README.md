<div align="center">

# 🛒 Мини-магазин

**Высоконагруженное приложение интернет-магазина — практикум ПМ01**

REST API на FastAPI с базой на 200 000 товаров и 500 000 заказов,
шаг за шагом превращённый в отказоустойчивую систему из 24 контейнеров

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis_Cluster-7.4-DC382D?logo=redis&logoColor=white)
![RabbitMQ](https://img.shields.io/badge/RabbitMQ-3.13-FF6600?logo=rabbitmq&logoColor=white)
![Nginx](https://img.shields.io/badge/Nginx-1.27-009639?logo=nginx&logoColor=white)
![Prometheus](https://img.shields.io/badge/Prometheus-3.5-E6522C?logo=prometheus&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-12.1-F46800?logo=grafana&logoColor=white)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white)
![k6](https://img.shields.io/badge/k6-2.4-7D64FF?logo=k6&logoColor=white)

</div>

---

## ✨ Что получилось

| | Лаб 1 (старт) | Лаб 8 (финал) | |
|---|---:|---:|---|
| **p95 всех запросов** | 168 мс | **7,1 мс** | в 24 раза быстрее |
| **p95 оформления заказа** | 235 мс | **21,5 мс** | в 11 раз быстрее |
| **CPU базы данных** | до 800% | **~10%** | нагрузку забрали кэши, реплики и индексы |
| **Предельная нагрузка** | — | **667 RPS** при 300 пользователях | 0 ошибок |
| **Отказ узла** | падает всё | **0 ошибок** | воркер, мастер Redis (реплика БД — 8,8%, см. опыты) |

![Дашборд Grafana во время нагрузочного теста](docs/img/grafana-app.png)

<sub>Дашборд Grafana (01.12): сначала `load.js` (~12:40), затем всплеск заказов `orders.js` — очередь RabbitMQ растёт до ~11 тыс. и разбирается со скоростью ~50/с. Ошибок 5xx нет.</sub>

## 📑 Содержание

- [Архитектура](#-архитектура)
- [Быстрый старт](#-быстрый-старт)
- [Как проходит запрос](#-как-проходит-запрос)
- [Лабораторные работы](#-лабораторные-работы)
- [Результаты замеров](#-результаты-замеров)
- [Опыты с отказами](#-опыты-с-отказами)
- [Подводные камни](#-подводные-камни-и-как-их-обошли)
- [Структура проекта](#-структура-проекта)

---

## 🏗 Архитектура

```mermaid
flowchart LR
    U(["👤 Клиент"]) --> EDGE["edge<br/>CDN-кэш 10 с"]
    EDGE --> LB["lb<br/>Nginx least_conn"]
    LB --> A1["app1"] & A2["app2"] & A3["app3"]

    subgraph APP ["Воркеры FastAPI · 0,5 ядра каждый"]
        A1
        A2
        A3
    end

    APP -- "кэш" --> RC[("Redis Cluster<br/>3 мастера + 3 реплики")]
    APP -- "SQL" --> PGB["PgBouncer<br/>пул соединений"]
    APP -- "заказы" --> MQ[["RabbitMQ<br/>очередь orders.process"]]
    MQ --> CONS["consumer<br/>оплата заказа"]
    CONS --> PGB

    PGB -- "запись" --> PG[("PostgreSQL<br/>primary")]
    PGB -- "чтение" --> R1[("реплика 1")] & R2[("реплика 2")]
    PG -.->|поток WAL| R1 & R2

    subgraph MON ["Мониторинг"]
        PROM["Prometheus<br/>опрашивает /metrics<br/>всех сервисов раз в 5 с"] --> GRAF["Grafana<br/>дашборд"]
    end
```

| Компонент | Зачем | Лаба |
|---|---|:---:|
| **FastAPI + asyncpg** | API магазина; асинхронность — один процесс держит сотни соединений | 1 |
| **Nginx (lb)** | раздаёт запросы трём воркерам, переживает падение любого | 2 |
| **Redis Cluster** | кэш горячих данных; 6 узлов — шардирование и автоматический failover | 3–4 |
| **RabbitMQ + consumer** | медленная оплата вынесена из запроса пользователя | 5 |
| **PostgreSQL primary + 2 реплики** | запись на primary, чтение — с реплик | 6 |
| **PgBouncer** | тысячи клиентских соединений → десятки настоящих | 7 |
| **Edge (Nginx proxy_cache)** | модель CDN: одинаковые ответы отдаются, не доходя до приложения | 8 |
| **Prometheus + Grafana** | метрики всех сервисов и дашборд | 8 |

---

## 🚀 Быстрый старт

Нужен **Docker Desktop** (Docker выделить не меньше 5 ГБ памяти).

```powershell
git clone https://github.com/MarFaus/shop_pm01_home.git shop
cd shop
docker compose --profile monitoring up -d --build
docker compose ps
# Лаб 7: индексы ставятся вручную, чтобы был замер «до/после»
docker compose exec pg-primary psql -U shop -d shop -f /sql/indexes.sql
```

> [!NOTE]
> Первый запуск идёт 1–2 минуты: Docker скачивает образы, грузит 700 000 строк в базу и копирует её на реплики.
> Всё готово, когда `pg-primary`, реплики и `rabbitmq` в статусе `healthy`, остальные — `Up`.
> `redis-init` в статусе `Exited (0)` — одноразовый контейнер, так и должно быть.
> В Git Bash перед командами с путями внутри контейнера (`/sql/...`, `/scripts/...`) — `export MSYS_NO_PATHCONV=1`.
> Сквозная проверка всех лаб: `bash scripts/smoke.sh` (26 проверок, ожидается `FAIL=0`).

| Что | Адрес | Вход |
|---|---|---|
| 🛍 **Витрина магазина** | http://localhost:8080/ | — |
| 🛒 API магазина (через edge-кэш) | http://localhost:8080 | — |
| 📖 Swagger — все методы API | http://localhost:8080/docs | — |
| 📊 Grafana, дашборд «Мини-магазин» | http://localhost:3000 | без входа · `admin` / `admin` |
| 🔥 Prometheus | http://localhost:9090/targets | — |
| 🐰 RabbitMQ | http://localhost:15672 | `shop` / `shop` |

### 🛍 Витрина

Страница для людей поверх того же API: хиты недели, 50 категорий, поиск, карточка товара и покупка.
После покупки видно, как заказ проходит очередь: «принят» → «оплачен» (consumer, ~0,2 с).
Внизу — **журнал запросов**: на каждый запрос страницы видно, ответил ли edge-кэш, какой воркер
обработал запрос и было ли попадание в Redis. Это наглядная демонстрация лаб 2, 3, 5 и 8.

<img src="docs/img/shop.png" alt="Витрина: хиты недели, 50 категорий и журнал запросов" width="100%">

Файлы — [`edge/static/index.html`](edge/static/index.html) и `style.css`, отдаёт их edge-nginx (`X-Cache-Status: EDGE-STATIC`).
Нагрузочный тест витрину не трогает.

```powershell
docker compose down      # остановить, данные сохранятся
docker compose down -v   # остановить и удалить базы, очереди, метрики
```

<details>
<summary>📖 Swagger: все методы API</summary>

![Swagger](docs/img/swagger.png)

| Метод | Что делает | Откуда данные |
|---|---|---|
| `GET /products/{id}` | карточка товара | Redis → реплика |
| `GET /products?category_id=` | товары категории, сначала дорогие | Redis → реплика |
| `GET /products/search?q=` | поиск по названию (не кэшируется) | реплика |
| `GET /stats/top-products` | топ-10 продаж за неделю | Redis → реплика |
| `POST /orders` | заказ: резерв товара + очередь на оплату, ответ `202` | primary + RabbitMQ |
| `GET /orders/{id}` | заказ по номеру (`pending` → `processed`) | primary |
| `GET /health` | состояние воркера, кэша и реплик | — |
| `GET /admin/cache-node/{id}` | на каком узле Redis лежит ключ товара | Redis Cluster |
| `GET /admin/replication` | состояние реплик (`pg_stat_replication`) | primary |

</details>

---

## 🔀 Как проходит запрос

**Просмотр товара** — чем раньше найден ответ, тем быстрее:

```mermaid
sequenceDiagram
    autonumber
    participant К as Клиент
    participant E as edge (CDN)
    participant A as app1..3
    participant R as Redis Cluster
    participant DB as PostgreSQL

    К->>E: GET /products/42
    alt есть в кэше edge (≤10 с)
        E-->>К: 200 · X-Cache-Status: HIT · ~0,4 мс
    else нет
        E->>A: через lb
        A->>R: GET product:42
        alt есть в Redis (≤60 с)
            R-->>A: JSON
        else нет
            A->>DB: SELECT ... WHERE id = 42
            A->>R: SET product:42 EX 60
        end
        A-->>E: 200 · X-Cache: HIT/MISS
        E-->>К: ответ + сохранить на 10 с
    end
```

**Заказ** — пользователь не ждёт медленный платёжный шлюз:

```mermaid
sequenceDiagram
    autonumber
    participant К as Клиент
    participant A as app
    participant DB as PostgreSQL primary
    participant Q as RabbitMQ
    participant C as consumer

    К->>A: POST /orders
    A->>DB: BEGIN · SELECT ... FOR UPDATE · stock − 1 · INSERT (pending) · COMMIT
    A->>Q: publish {order_id} (persistent) — после COMMIT
    A-->>К: 202 Accepted · status: pending · ~15 мс
    Q->>C: сообщение
    C->>C: «платёжный шлюз» 0,2 с
    C->>DB: UPDATE status = processed WHERE status = pending
    C->>Q: ack
```

Пример ответа: заголовки показывают оба уровня кэша и воркер, который обработал запрос.

```http
HTTP/1.1 200 OK
x-cache: MISS                ← Redis в приложении (лаб 3)
x-instance: app2             ← какой воркер ответил (лаб 2)
X-Upstream: 172.18.0.21:8000 ← адрес воркера от балансировщика
X-Cache-Status: HIT          ← edge-кэш (лаб 8): этот ответ отдал edge
```

---

## 🧪 Лабораторные работы

Каждая лаба — отдельный коммит с тегом. Код на любом этапе: `git checkout lab-3`. Что изменилось за лабу: `git diff lab-2 lab-3`.

<details>
<summary><b>Лаб 0 · Подготовка</b> — структура проекта и git</summary>

`.gitignore` и `.gitattributes`. Второй файл важен на Windows: он заставляет git хранить `.sh`, `.conf` и `.sql` с переводами строк LF. Иначе скрипты внутри Linux-контейнеров падают с ошибкой `/bin/sh^M`.

</details>

<details>
<summary><b>Лаб 1 · Приложение и БД</b> — FastAPI + PostgreSQL в Docker, первый замер</summary>

**Сделано:** API магазина (`app/main.py`), схема и тестовые данные (`db/init/01_schema.sql`), Dockerfile, compose, нагрузочный тест `k6/load.js`. Сделано и задание «Сделайте сами» — `GET /orders/{id}`.

В коде три намеренно «тяжёлых» места:

| Место | Почему медленно | Чем вылечено |
|---|---|---|
| `GET /products/search` | `ILIKE '%...%'` перебирает все 200 000 товаров | кэш (3), GIN-индекс (7) |
| `GET /stats/top-products` | агрегация по 500 000 заказов | кэш (3), индекс `INCLUDE` (7) |
| `POST /orders` | ждёт «платёжный шлюз» 0,2 с | очередь (5) |

**Результат:** 239 RPS, p95 168 мс. Узкое место — **postgres, до 800% CPU**.

</details>

<details>
<summary><b>Лаб 2 · Балансировщик</b> — Nginx + 3 воркера</summary>

**Сделано:** `nginx/default.conf` и три воркера через YAML-якорь `&app`.

- `least_conn` — новый запрос отдаётся наименее занятому воркеру. Запросы у нас очень разные: 3 мс у карточки и 200 мс у заказа.
- `proxy_next_upstream` — если воркер упал, GET повторяется на другом. POST не повторяется: иначе можно создать заказ дважды.
- `zone` + `resolve` — nginx замечает новый IP пересозданного контейнера (см. [подводные камни](#-подводные-камни-и-как-их-обошли)).

**Результат:** нагрузка на каждый воркер упала с 50% до ~21% CPU. Остановка `app2` под нагрузкой — **0 ошибок**.

</details>

<details>
<summary><b>Лаб 3 · Кэш Redis</b> — cache-aside, TTL, инвалидация</summary>

**Сделано:** `app/cache.py`. Схема cache-aside: ищем в Redis → не нашли — берём из БД и кладём с TTL → данные изменились — удаляем ключ.

| Ключ | TTL | Инвалидация |
|---|---|---|
| `product:{id}` | 60 с | удаляется после заказа (остаток изменился) |
| `products:cat:{cat}:{limit}:{offset}` | 30 с | только TTL |
| `stats:top-products` | 30 с | только TTL |

Поиск не кэшируется: уникальных запросов слишком много. Выключить кэш для сравнения — переменная `CACHE_ENABLED=0`.

Если Redis недоступен, магазин работает напрямую с БД: кэш ускоряет, но не хранит данные.

**Результат:** CPU postgres упал **с 780% до 30%**, медиана ответа — 1,9 мс.

</details>

<details>
<summary><b>Лаб 4 · Redis Cluster</b> — 6 узлов, шардирование, failover</summary>

**Сделано:** `redis/redis.conf` и `redis/init-cluster.sh` (узлы на постоянных адресах 172.30.0.11–16). Ключи делятся между мастерами по слотам: `CRC16(ключ) mod 16384`.

```
redis-1 master 0-5460        redis-4..6 — реплики
redis-2 master 5461-10922
redis-3 master 10923-16383
```

**Опыт:** `redis-1` остановили под нагрузкой. Через 5 с его реплика `redis-5` стала мастером, вернувшийся `redis-1` встал репликой. **0 ошибок**, но отдельные запросы ждали до 11,7 с, пока клиент искал новый мастер (в `cache.py` методички нет таймаута).

</details>

<details>
<summary><b>Лаб 5 · RabbitMQ</b> — асинхронная обработка заказов</summary>

**Сделано:** `app/mq.py`, `app/consumer.py`, `rabbitmq/limits.conf`, тест всплеска `k6/orders.js`. Очередь — `orders.process`.

Чтобы заказ не потерялся:
- очередь `durable`, сообщения `persistent`;
- публикация — **после** коммита, ack — только после записи в БД;
- `UPDATE ... WHERE status = 'pending'` — повторное сообщение ничего не испортит (идемпотентность);
- `prefetch = 10`, оплата 0,2 с → один consumer разбирает ~50 заказов/с.

![Очередь orders.process в RabbitMQ после всплеска заказов](docs/img/rabbitmq-queue.png)

<sub>После `orders.js` (254 заказа/с, p95 103 мс): в работе 10 сообщений (Unacked = prefetch), consumer подтверждает ~48/с, остальное ждёт в очереди.</sub>

**Результат:** p95 заказа **упал с 210 до 25 мс**, общий p95 — с 205 до 11 мс.

</details>

<details>
<summary><b>Лаб 6 · Реплики PostgreSQL</b> — чтение с реплик, запись в primary</summary>

**Сделано:** `db/init/02_replication.sh`, `db/replica-entrypoint.sh`, `app/db.py`.

- Реплика при первом запуске копирует базу (`pg_basebackup`), затем получает изменения потоком WAL.
- Запас WAL для реплик — `wal_keep_size = 512MB` (слоты не используются, как в методичке).
- `app/db.py`: `db.write` — primary, `db.read` — реплики по кругу (`itertools.cycle`).
- `GET /orders/{id}` читается с primary — **read-your-writes**: покупатель сразу видит свой заказ.

```
$ curl -s localhost:8080/admin/replication
[{"client_addr": "172.30.1.x", "state": "streaming", ...}, {"state": "streaming", ...}]
```

**Результат:** чтение ушло с primary на реплики. Остановка реплики под нагрузкой — **8,8% ошибок**: `db.py` из методички не обходит упавшую реплику (это вопрос 4 лаб 6, ответ в [ОТВЕТЫ.md](ОТВЕТЫ.md)).

</details>

<details>
<summary><b>Лаб 7 · PgBouncer и тюнинг</b> — пул соединений, postgresql.conf, индексы</summary>

**Сделано:** `pgbouncer/` (базы `shop_rw`, `shop_ro1`, `shop_ro2`), `db/conf/postgresql.conf`, `db/init/03_extensions.sql`, `db/sql/indexes.sql`, `analyze.sql`, `reset-stats.sql`, `k6/search.js`.

**Индексы** (EXPLAIN ANALYZE на реплике до → после, `db/sql/analyze.sql`):

| Запрос | До | После | Индекс |
|---|---:|---:|---|
| Список категории | 10,2 мс | **0,19 мс** | B-tree `(category_id, price DESC)` |
| Поиск `ILIKE '%…%'` | 1,3 мс | **0,75 мс** | GIN по триграммам `pg_trgm` |
| Топ продаж за неделю | 51,7 мс | **24,9 мс** | `(created_at) INCLUDE (...)` → Index Only Scan |

Под нагрузкой (`k6/search.js`): p95 списка 35 → 9,5 мс, поиска 15 → 3,6 мс, CPU реплик ~284% → ~26%.

**PgBouncer** в режиме `transaction`: много дешёвых клиентских соединений → до 15 реальных на базу. Кэш prepared statements asyncpg отключён (`DB_STATEMENT_CACHE_SIZE=0`).

**`pg_stat_statements`:** средний список 15,8 → 1,37 мс, поиск 3,95 → 0,65 мс.

![Соединения PostgreSQL в Grafana](docs/img/grafana-postgres.png)

<sub>Соединения с PostgreSQL по состояниям во время нагрузки: благодаря PgBouncer их не больше ~15.</sub>

</details>

<details>
<summary><b>Лаб 8 · CDN и мониторинг</b> — edge-кэш, Prometheus, Grafana</summary>

**Edge-кэш** (`edge/default.conf`) — модель CDN перед балансировщиком:
- «микрокэш» 10 с только для `/products` и `/stats`: заказы никогда не кэшируются;
- `proxy_cache_lock` — за устаревшим ответом к приложению идёт один запрос, а не сто;
- `proxy_cache_use_stale` — если приложение упало, отдаётся последняя копия.

**Мониторинг:** приложение отдаёт `/metrics` (`app_requests_total`, гистограмма `app_request_duration_seconds` по шаблонам маршрутов, `app_cache_total`). Экспортеры отдают метрики PostgreSQL, Redis Cluster и nginx (`stub_status` у lb), у RabbitMQ встроенный плагин. Prometheus опрашивает 7 целей; дашборд Grafana (6 панелей методички + 5xx) подгружается из `monitoring/grafana/dashboards/shop.json`.

![Цели Prometheus: все 7 в состоянии UP](docs/img/prometheus-targets.png)

![Доля попаданий в кэш Redis и очередь RabbitMQ](docs/img/grafana-cache-queue.png)

**Результат:** 294,8 RPS, p95 **7,1 мс**, 0 ошибок; CPU воркеров ~13% (в лаб 7 было ~32%).

</details>

---

## 📈 Результаты замеров

Тест `k6/load.js`: до 50 пользователей, 70 секунд, смесь «обычного дня магазина» — 60% карточек, 20% списков, 10% топа, 5% поиска, 5% заказов.

```mermaid
xychart-beta
    title "p95 времени ответа, мс"
    x-axis ["Лаб 1", "Лаб 2", "Лаб 3", "Лаб 4", "Лаб 5", "Лаб 6", "Лаб 7", "Лаб 8"]
    y-axis "мс" 0 --> 220
    bar [168, 205, 205, 206, 10.5, 12.7, 12.1, 7.1]
```

| Лаб | RPS | p95, мс | Ошибки | p95 search | p95 order | Узкое место |
|:---:|---:|---:|---:|---:|---:|---|
| 1 | 238,6 | 168,4 | 0% | 19,4 | 235,2 | postgres (до 800% CPU) |
| 2 | 240,3 | 204,7 | 0% | 13,0 | 216,8 | postgres (до 780% CPU) |
| 3 | 266,3 | 204,6 | 0% | 7,3 | 209,9 | воркеры app; postgres 30% |
| 4 | 261,6 | 205,8 | 0% | 14,1 | 220,6 | воркеры app |
| 5 | 289,2 | **10,5** | 0% | 9,3 | **39,3** | воркеры app |
| 6 | 287,9 | 12,7 | 0% | 10,4 | 24,9 | воркеры app; primary ~5% |
| 7 | 288,6 | 12,1 | 0% | 8,9 | 28,0 | воркеры app; БД почти без нагрузки |
| 8 | 294,8 | 7,1 | 0% | 0,65 | 21,5 | нет — упёрлись в сам тест |

Строки 1–7 — первая версия проекта (ноябрь), строка 8 — итоговый стенд после сверки с методичкой (1 декабря).

> [!TIP]
> **Почему RPS почти не растёт?** Его ограничивает сам тест: в среднем ~30 пользователей, и каждый после запроса ждёт 0,1 с, то есть больше ~300 RPS не получится при любом сервере. Прогресс видно по p95 и по загрузке CPU. Настоящий предел показывает стресс-тест `k6/stress.js`: **667 RPS** при 300 пользователях.
>
> Почему p95 в лабах 2–4 ~205 мс: 5% запросов — заказы, а они синхронно ждут шлюз 0,2 с. После очереди (лаб 5) это ушло.

Полный журнал с пояснениями — [ЖУРНАЛ.md](ЖУРНАЛ.md), отчёты k6 — в папке [`results/`](results/).

Отчёты по каждой лабе в Word (цель, код, тесты, замеры, ответы на вопросы) — в папке [`docs/report/`](docs/report/).

```powershell
docker compose run --rm k6 run /scripts/load.js     # основной замер (70 с)
docker compose run --rm k6 run /scripts/orders.js   # всплеск заказов (смотреть очередь в RabbitMQ)
docker compose run --rm k6 run /scripts/search.js   # лаб 7: список и поиск до/после индексов
docker compose run --rm k6 run /scripts/stress.js   # 300 пользователей
```

---

## 💥 Опыты с отказами

Во время `load.js` останавливаем компонент (`docker compose stop ...`), через 20 с запускаем обратно.

| Что уронили | Что произошло | Ошибок |
|---|---|:---:|
| воркер `app2` | nginx исключил его и повторил GET-запросы на других | **0** из 20 562 |
| мастер Redis `redis-1` | через 5 с `redis-5` стал мастером, вернувшийся узел — репликой; отдельные запросы ждали до 11,7 с | **0** из 17 620 |
| реплика `pg-replica2` | `db.py` продолжал слать на неё чтение по кругу | **1 767** из 20 082 (8,8%) |
| всплеск `orders.js` (254 заказа/с) | очередь выросла до ~7 400 и разбиралась ~50/с | **0** из 11 459 |

---

## 🪤 Подводные камни и как их обошли

Это то, что не написано в методичке, но реально случилось при сборке.

| Симптом | Причина | Решение |
|---|---|---|
| Redis: `FATAL CONFIG ... wrong number of arguments` | в `redis.conf` методички комментарий `#` в одной строке с параметром | комментарии вынесены на отдельные строки |
| PgBouncer: `invalid value "2000 ; клиентов…"` | то же с `;` в `pgbouncer.ini` | то же |
| `POST /orders` висел **30 с**, 25% ошибок | RabbitMQ занимает ~180 МБ уже без нагрузки, порог 180MB из методички сразу включал memory alarm и блокировал издателей | порог 256MiB, `mem_limit: 384m` (`rabbitmq/limits.conf`) |
| RabbitMQ — 150–220% CPU в `docker stats` | healthcheck `rabbitmq-diagnostics` запускает отдельную Erlang-VM | оставлен как в методичке; в журнале не считается узким местом |
| После пересоздания воркеров — **502** | nginx запомнил старые IP контейнеров | `resolver 127.0.0.11` + `zone` + `server ... resolve` (lb и edge) |
| Реплика читала не ту базу после пересоздания | PgBouncer закэшировал DNS, IP поменялись местами | `dns_max_ttl = 2` |
| Скрипты в контейнере: `/bin/sh^M` | Windows-переводы строк | `.gitattributes` с `eol=lf` |
| В Git Bash `/sql/indexes.sql` → `C:/Program Files/Git/sql/...` | MSYS подменяет пути | `MSYS_NO_PATHCONV=1` или PowerShell |

**Отступления от методички** (всё остальное — как в ней): исправленные комментарии в `redis.conf` и `pgbouncer.ini`; память RabbitMQ; `resolve`/`zone` в nginx; `dns_max_ttl` в PgBouncer; `stub_status` на lb для nginx-exporter; закреплённые версии образов и пакетов; витрина в `edge/static` с вынесенным `style.css`; дашборд Grafana сохранён в JSON и подгружается provisioning'ом.

Проект проверен с нуля: чистый `git clone` → `docker compose up -d --build` → все проверки по 8 лабам проходят примерно за 90 секунд.

---

## 📁 Структура проекта

```
shop/
├── docker-compose.yml          23 сервиса + k6: вся система в одном файле
├── app/
│   ├── main.py                 API магазина, метрики
│   ├── cache.py                cache-aside поверх Redis Cluster
│   ├── db.py                   db.write → primary, db.read → реплики по кругу
│   ├── mq.py                   публикация заказов в RabbitMQ
│   ├── consumer.py             обработка заказов из очереди
│   ├── Dockerfile
│   └── requirements.txt        версии закреплены
├── db/
│   ├── init/                   схема + 700 000 строк, репликация, расширения
│   ├── conf/postgresql.conf    память, SSD, репликация, pg_stat_statements
│   ├── sql/                    indexes.sql, analyze.sql, reset-stats.sql
│   └── replica-entrypoint.sh   запуск реплики через pg_basebackup
├── nginx/default.conf          балансировщик
├── edge/                       default.conf (CDN-кэш), static/ (витрина)
├── redis/                      конфиг узла и сборка кластера
├── rabbitmq/limits.conf
├── pgbouncer/                  pgbouncer.ini, userlist.txt
├── monitoring/                 prometheus.yml, Grafana: источник + дашборд
├── k6/                         load.js, orders.js, search.js, stress.js
├── results/                    отчёты k6, docker stats, планы запросов
├── docs/report/                отчёты по лабам 0–8 (.docx, первая версия)
├── scripts/smoke.sh            сквозная проверка стенда (26 проверок)
├── ЖУРНАЛ.md                   журнал замеров
└── ОТВЕТЫ.md                   ответы на контрольные вопросы
```

<details>
<summary>🔍 Команды для проверки каждой лабы</summary>

```powershell
# Лаб 1–2: воркеры по очереди (поле instance), 404 для несуществующего заказа
curl.exe http://localhost:8080/
curl.exe http://localhost:8080/orders/999999999

# Лаб 3, 8: X-Cache (Redis) и X-Cache-Status (edge)
curl.exe -i http://localhost:8080/products/42

# Лаб 4: состав кластера, на каком узле ключ
docker compose exec redis-1 redis-cli cluster nodes
curl.exe http://localhost:8080/admin/cache-node/42

# Лаб 5: заказ — сразу pending, через 0,2 с processed
curl.exe -X POST http://localhost:8080/orders -H "Content-Type: application/json" -d '{\"product_id\": 5}'

# Лаб 6: реплики; запись на реплику запрещена
curl.exe http://localhost:8080/admin/replication
docker compose exec pg-replica1 psql -U shop -d shop -c "DELETE FROM products WHERE id = 1"

# Лаб 7: пулы PgBouncer, планы запросов
docker compose exec -e PGPASSWORD=shop pg-primary psql -h pgbouncer -p 6432 -U shop pgbouncer -c "SHOW POOLS"
docker compose exec pg-replica1 psql -U shop -d shop -f /sql/analyze.sql
```

</details>

---

<div align="center">

📊 [Журнал замеров](ЖУРНАЛ.md) · ❓ [Ответы на контрольные вопросы](ОТВЕТЫ.md) · 📁 [Отчёты k6](results/) · 📝 [Отчёты по лабам](docs/report/)

</div>
