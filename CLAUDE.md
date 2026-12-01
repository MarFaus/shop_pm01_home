# Заметки по проекту

## Что это
Практикум ПМ01 «Мини-магазин», 8 лаб по полной методичке (docx с шагами и контрольными вопросами).
1 декабря проект сверен с методичкой: имена сервисов, код app/, конфиги, k6-скрипты — как в ней,
отступления перечислены в README («Отступления от методички»).
- Этот репозиторий (`shop_pm01_home`) — готовый рабочий проект, делает Claude.
- `shop_pm01_full` — пользователь делает сам по шагам для преподавателя. Туда не пушить.
- Теги lab-0..lab-8 стоят на коммитах первой версии (ноябрь); сверка — отдельным коммитом поверх, теги не двигали.

## Запуск
- Сначала Docker Desktop (без него `failed to connect to the docker API`).
- `docker compose --profile monitoring up -d --build`, затем `docker compose ps`. С нуля ~1–2 мин.
- Индексы (лаб 7) вручную, чтобы был замер до/после:
  `docker compose exec pg-primary psql -U shop -d shop -f /sql/indexes.sql`.
- Проверка: `bash scripts/smoke.sh` → 26 PASS (индексы должны быть уже применены).
- Замеры: `docker compose run --rm k6 run /scripts/load.js` (и orders.js, search.js, stress.js).
- Чистая база: `docker compose down -v` (init-скрипты идут только на пустом томе).

## Подводные камни (уже наступили)
- Git Bash превращает `/scripts/...`, `/sql/...` в `C:/Program Files/Git/...` → `export MSYS_NO_PATHCONV=1`.
- В redis.conf и pgbouncer.ini методички комментарии в одной строке с параметром — оба сервиса падают.
  Комментарии вынесены на свои строки.
- RabbitMQ: порог памяти 180MB из методички = память без нагрузки → блокировка издателей, POST висел 30 с.
  Сейчас 256MiB при mem_limit 384m.
- Healthcheck `rabbitmq-diagnostics` даёт у rabbitmq всплески 150–220% CPU в docker stats — не путать
  с узким местом (оставлен как в методичке).
- nginx (lb, edge) и PgBouncer кэшируют IP контейнеров → `resolve`/`zone`, `dns_max_ttl = 2`.
- `db.py` из методички не обходит упавшую реплику: опыт stop pg-replica2 даёт ~9% ошибок. Это
  ответ на вопрос 4 лаб 6 — специально не исправлено.
- `cache.py` без таймаута: при отказе мастера Redis отдельные запросы ждут до ~12 с.
- В старом томе rabbitdata остались очереди `orders`, `orders.dead` от первой версии — безвредно.
- Помощник замеров (k6 + max CPU из docker stats) был в scratchpad сессии; при повторе — так же.

## Решения
- Заказ: 202 + `pending`, оплату делает consumer (prefetch 10 → ~50 заказов/с), публикация после коммита.
- Витрина — edge/static (index.html + style.css), отдаётся edge на `/`; дашборд Grafana — JSON, uid `shop`.
- Версии образов и пакетов закреплены.

## Не сделано / устарело
- Отчёты docs/report пересобраны 01.12 под итоговый стенд (без титула, как раньше): код из репо, k6 лаб 1–6 —
  с первой версии. Сборка: `python ~/.claude/skills/lab-report/scripts/build_report.py spec_labN.json out.docx`.
  Генератор спеков/схем был в scratchpad сессии — при правке кода менять spec_labN.json вручную.
- docs/img (картинки README) — ещё с первой версии; свежие снимки лежат в docs/report/shots.
- Grafana: форма входа в Playwright не срабатывает — снимать через заголовок Basic auth.
- Failover primary (Patroni), по одному экземпляру PgBouncer/lb/edge/RabbitMQ — вне методички.
