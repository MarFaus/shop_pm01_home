#!/bin/bash
# Сквозная проверка стенда по пунктам «Проверка» методички (0 FAIL — всё работает).
# Запуск из корня проекта при поднятом стенде:
#   docker compose --profile monitoring up -d --build
#   bash scripts/smoke.sh
export MSYS_NO_PATHCONV=1
P=0; F=0
ok()   { echo "PASS  $1"; P=$((P+1)); }
bad()  { echo "FAIL  $1  -> $2"; F=$((F+1)); }
check(){ if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "ожидали [$3], получили [$2]"; fi; }
psqlc(){ docker compose exec -T "$1" psql -U shop -d shop -tAc "$2" 2>&1 | tr -d '\r'; }
hdr()  { curl -si "$1" | grep -i "^$2:" | awk '{print $2}' | tr -d '\r'; }
json() { python -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
B=localhost:8080

# Лаб 1
check "Лаб1 товаров 200000"          "$(psqlc pg-primary 'select count(*) from products')" "200000"
check "Лаб1 /docs открывается"       "$(curl -s -o /dev/null -w '%{http_code}' $B/docs)" "200"
check "Лаб1 GET /orders/999999999"   "$(curl -s -o /dev/null -w '%{http_code}' $B/orders/999999999)" "404"
# Лаб 2
inst=$(for i in $(seq 9); do curl -s $B/health | json "d['instance']"; done | tr -d '\r' | sort -u | tr '\n' ' ')
check "Лаб2 по очереди app1, app2, app3" "$inst" "app1 app2 app3 "
# Лаб 3 (через edge кэш тоже есть — смотрим заголовок X-Cache приложения на запросе мимо edge-кэша)
id=$((RANDOM % 150000 + 1000))
check "Лаб3 первый запрос MISS"      "$(hdr "$B/products/$id?nocache=1" x-cache)" "MISS"
docker compose exec -T app1 python -c "import urllib.request as u;u.urlopen('http://localhost:8000/products/$id')" >/dev/null
check "Лаб3 повторный запрос HIT"    "$(docker compose exec -T app1 python -c "import urllib.request as u;print(u.urlopen('http://localhost:8000/products/$id').headers['X-Cache'])" | tr -d '\r')" "HIT"
check "Лаб3 ключ с TTL в Redis"      "$(docker compose exec -T redis-1 redis-cli -c TTL product:$id | tr -d '\r' | awk '{print ($1>0 && $1<=60)?"ok":$1}')" "ok"
# Лаб 4
check "Лаб4 cluster_state:ok"        "$(docker compose exec -T redis-1 redis-cli cluster info | grep cluster_state | tr -d '\r')" "cluster_state:ok"
check "Лаб4 3 master + 3 slave"      "$(docker compose exec -T redis-1 redis-cli cluster nodes | grep -c master) $(docker compose exec -T redis-1 redis-cli cluster nodes | grep -c slave)" "3 3"
nodes=$(for i in 1 2 3 4 5 6 7 8 9; do curl -s $B/admin/cache-node/$i | json "d['node']"; done | tr -d '\r' | sort -u | wc -l)
check "Лаб4 ключи на разных узлах"   "$([ "$nodes" -ge 2 ] && echo yes)" "yes"
# Лаб 5
R=$(curl -s -XPOST $B/orders -H 'Content-Type: application/json' -d '{"product_id":77,"quantity":1}' -w ' %{http_code}')
check "Лаб5 POST /orders 202"        "${R##* }" "202"
check "Лаб5 сразу pending"           "$(echo "${R% *}" | json "d['status']")" "pending"
OID=$(echo "${R% *}" | json "d['id']")
sleep 1.5
check "Лаб5 через секунду processed" "$(curl -s $B/orders/$OID | json "d['status']")" "processed"
# Лаб 6
check "Лаб6 две реплики streaming"   "$(curl -s $B/admin/replication | json "' '.join(sorted(r['state'] for r in d))")" "streaming streaming"
check "Лаб6 реплика read-only"       "$(psqlc pg-replica1 "DELETE FROM products WHERE id = 1" | grep -c 'read-only transaction')" "1"
check "Лаб6 в коде нет db.fetch без .read/.write" "$(grep -cE 'state\.db\.(fetch|acquire)' app/main.py)" "0"
# Лаб 7
check "Лаб7 SHOW POOLS: три базы"    "$(docker compose exec -T -e PGPASSWORD=shop pg-primary psql -h pgbouncer -p 6432 -U shop pgbouncer -tAc 'SHOW POOLS' | cut -d'|' -f1 | grep -c '^shop_')" "3"
check "Лаб7 расширения"              "$(psqlc pg-primary "select count(*) from pg_extension where extname in ('pg_stat_statements','pg_trgm')")" "2"
check "Лаб7 индексы на реплике"      "$(psqlc pg-replica2 "select count(*) from pg_indexes where indexname like 'idx_%'")" "5"
check "Лаб7 нет Seq Scan в планах"   "$(docker compose exec -T pg-replica1 psql -U shop -d shop -f /sql/analyze.sql | grep -cE 'Seq Scan on (products|orders)')" "0"
# Лаб 8
check "Лаб8 витрина на /"            "$(curl -s -o /dev/null -w '%{http_code}' $B/)" "200"
check "Лаб8 статика EDGE-STATIC"     "$(hdr $B/static/style.css x-cache-status)" "EDGE-STATIC"
curl -s -o /dev/null "$B/products?category_id=9"
check "Лаб8 повторный GET каталога HIT" "$(hdr "$B/products?category_id=9" x-cache-status)" "HIT"
check "Лаб8 заказ BYPASS"            "$(curl -si -XPOST $B/orders -H 'Content-Type: application/json' -d '{"product_id":88}' | grep -i '^x-cache-status' | awk '{print $2}' | tr -d '\r')" "BYPASS"
up=$(curl -s localhost:9090/api/v1/targets | json "str(sum(x['health']=='up' for x in d['data']['activeTargets']))+'/'+str(len(d['data']['activeTargets']))")
check "Лаб8 все цели Prometheus UP"  "$up" "7/7"
check "Лаб8 дашборд Grafana (6+1 панелей)" "$(curl -s -u admin:admin localhost:3000/api/dashboards/uid/shop | json "len(d['dashboard']['panels'])")" "7"
echo "ИТОГО: PASS=$P FAIL=$F"
