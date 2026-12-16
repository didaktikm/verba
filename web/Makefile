IMAGE ?= ghcr.io/didaktikm/verba/web
TAG   ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
KB    ?= ../tools/products.py
IMGS  ?= ../data/bad/images.json
GUIDES ?= ../knowledge-base/bad/guides

kb:            ## пересобрать data/kb.json из базы знаний
	python3 tools/export_kb.py $(KB) data/kb.json $(IMGS) $(GUIDES)
	python3 tools/build_index.py

run:           ## локальный запуск (ассистент без ключа выключен); переменные берутся из .env, если он есть
	@if [ -f .env ]; then set -a; . ./.env; set +a; fi; \
	if [ -z "$${ACCESS_USERS:-}" ]; then \
	  pass="$$(python3 -c 'import secrets; print(secrets.token_hex(8))')"; \
	  ACCESS_USERS="verba:$$pass,verbaadmin:$$pass"; \
	  printf 'Локальный вход: verba или verbaadmin, пароль: %s\n' "$$pass"; \
	fi; \
	if [ -z "$${SESSION_SECRET:-}" ]; then \
	  SESSION_SECRET="$$(python3 -c 'import secrets; print(secrets.token_hex(32))')"; \
	fi; \
	export ACCESS_USERS SESSION_SECRET; \
	uvicorn app.main:app --reload --port 8080

test:          ## юнит-тесты (нужен pytest: pip install -r requirements-dev.txt)
	python3 -m pytest -q tests

bench:         ## замер скорости и автопроверка ответов модели напрямую: make bench LABEL=deepseek-flash [ENV=.env.gigachat]
	@if [ -f $(or $(ENV),.env) ]; then set -a; . ./$(or $(ENV),.env); set +a; fi; \
	python3 eval/bench_llm.py --label $(or $(LABEL),bench) $(ARGS) && python3 eval/check_eval.py eval/results/$(or $(LABEL),bench)

image:
	docker build --platform linux/amd64 -t $(IMAGE):$(TAG) -t $(IMAGE):latest .

push: image
	docker push $(IMAGE):$(TAG) && docker push $(IMAGE):latest

check-chart:   ## проверки Helm-чарта
	bash ../scripts/check-chart.sh

compare:       ## бюджетные модели RouterAI по очереди + общая сводка (список в eval/compare.py); свои: make compare MODELS="deepseek=.env sonnet=.env.routerai"
	python3 eval/compare.py $(MODELS)

models:        ## список моделей по ключу: make models ENV=.env.gigachat
	@if [ -f $(or $(ENV),.env) ]; then set -a; . ./$(or $(ENV),.env); set +a; fi; \
	python3 eval/bench_llm.py --label _ --list-models

.PHONY: compare models kb run test bench image push check-chart
