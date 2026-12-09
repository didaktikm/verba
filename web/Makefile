IMAGE ?= ghcr.io/didaktikm/verba/web
TAG   ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
KB    ?= ../tools/products.py
IMGS  ?= ../data/bad/images.json

kb:            ## пересобрать data/kb.json из базы знаний
	python3 tools/export_kb.py $(KB) data/kb.json $(IMGS)

run:           ## локальный запуск (ассистент без ключа выключен)
	ACCESS_USERS=verba:verba uvicorn app.main:app --reload --port 8080

image:
	docker build --platform linux/amd64 -t $(IMAGE):$(TAG) -t $(IMAGE):latest .

push: image
	docker push $(IMAGE):$(TAG) && docker push $(IMAGE):latest

check-chart:   ## проверки Helm-чарта
	bash ../scripts/check-chart.sh

.PHONY: kb run image push check-chart
