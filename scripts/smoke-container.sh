#!/usr/bin/env bash
# Запускает образ без ключа LLM и проверяет главную, вход и закрытые страницы.
set -euo pipefail
image=$1
password=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
cid=$(docker run -d --read-only --tmpfs /tmp -e "ACCESS_USERS=verba:$password" -e SESSION_SECRET=ci -e CACHE_PATH=/tmp/cache.sqlite -e DB_PATH=/tmp/verba.sqlite -p 18080:8080 "$image")
trap 'docker logs "$cid" | tail -20; docker rm -f "$cid" >/dev/null' EXIT
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:18080/healthz >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:18080/ | grep -q 'Каталог БАД'
[[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18080/formulary) == 303 ]]
[[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18080/api/products) == 401 ]]
jar=$(mktemp)
curl -fsS -c "$jar" -o /dev/null --data-urlencode 'username=verba' --data-urlencode "password=$password" http://127.0.0.1:18080/login
n=$(curl -fsS -b "$jar" http://127.0.0.1:18080/api/products | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["products"]))')
[[ $n -gt 0 ]]
printf 'Smoke OK: %s products\n' "$n"
