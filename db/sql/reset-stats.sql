-- Обнуляет статистику pg_stat_statements перед замером,
-- чтобы в analyze.sql попали только запросы текущего теста (лаба 7):
--   docker compose exec pg-replica1 psql -U shop -d shop -f /sql/reset-stats.sql
SELECT pg_stat_statements_reset();
