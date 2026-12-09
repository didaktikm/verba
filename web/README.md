# web/ — VERBA для врачей (verba.fdecraft.ru)

Отдельный контейнер с внутренним сайтом медицинского курорта VERBA:

| Страница | Что это | Доступ |
|---|---|---|
| `/` | О сервисе: что это и для кого | открыто |
| `/login` | Вход (форма в стиле verbamayr.ru) | открыто |
| `/formulary` | **Формуляр БАД**: поиск, фильтры по бренду и цели заезда, карточка с составом, режимом приёма, противопоказаниями, источниками и пробелами в данных | после входа |
| `/assistant` | **Ассистент врача** (пилот): чат, который подбирает варианты БАД из формуляра под пациента и пишет черновик рекомендаций | после входа |

Ассистент — поддержка решения. Он рекомендует только позиции формуляра (с артикулом), берёт дозировку из документации, проверяет противопоказания и взаимодействия и помечает, что должен проверить врач. Решение принимает врач.

## Как устроено

- `app/main.py` — FastAPI: страницы, `/api/products`, `/api/chat` (стриминг ответа модели), вход и сессии.
- `app/prompt.py` — правила ассистента и упаковка формуляра в контекст модели. Формуляр целиком (83 позиции, ~70 тыс. символов) уходит в системный промпт; провайдеры обычно кэшируют повторяющийся префикс, а одинаковые запросы отдаёт наш собственный кэш ответов.
- `app/static/` — HTML/CSS/JS без сборки. Шрифт Clear Sans (как на verbamayr.ru, лицензия Apache 2.0) лежит локально.
- `data/kb.json` — формуляр, сгенерированный из `tools/products.py` (база знаний в корне репозитория) скриптом `tools/export_kb.py`. Данные руками в JSON не правим.

Модель: подходит любой OpenAI-совместимый API (`/v1/chat/completions`). По умолчанию `jun/ext/gpt-6.2-sol` (прокси на OpenAI GPT-6.2 Sol) через `https://agents.ai.atechlab.ru/v1`: ответ около 27 секунд. Замер 09.12.2026 на одном запросе: jun-qwen-3.8 — 5–8 минут, jun-qwen-3.6 — около 1,5 минуты, но окно 32 тыс. токенов и сбои с иероглифами. Переключение на OpenAI GPT-6.2 Sol без пересборки: `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_MODEL=gpt-6.2-sol`, `OPENAI_SYSTEM_ROLE=developer`, `OPENAI_REASONING=medium`.

**Кэш ответов.** Каждый ответ сохраняется в SQLite (`/data/cache.sqlite`, том PVC). Повтор того же запроса (без учёта регистра, лишних пробелов и знаков в конце) отдаётся мгновенно с пометкой «из кэша», без повторного прохода модели по формуляру. В ключ входят модель, версия формуляра и версия правил (`PROMPT_VERSION` в `app/prompt.py`), поэтому после обновления базы БАД или правил старые ответы не используются. Кнопка «Пересчитать» под ответом запрашивает модель заново и обновляет кэш. Срок хранения — `CACHE_TTL_DAYS` (30 дней). В кэше лежит текст запросов врачей, поэтому персональные данные пациентов туда вводить нельзя.

Ключ API хранится только в Kubernetes Secret и никогда не попадает в браузер. Переписка не пишется в логи (в логах только расход токенов); ответы сохраняются только в кэше, см. выше.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `OPENAI_API_KEY` | — | ключ API; без него ассистент выключен, формуляр работает |
| `OPENAI_BASE_URL` | `https://agents.ai.atechlab.ru/v1` | OpenAI-совместимый endpoint |
| `OPENAI_MODEL` | `jun/ext/gpt-6.2-sol` | модель |
| `OPENAI_SYSTEM_ROLE` | `system` | `developer` для моделей OpenAI |
| `OPENAI_REASONING` | — | `low` / `medium` / `high`, если модель поддерживает |
| `OPENAI_MAX_TOKENS` | `4000` | лимит длины ответа |
| `CACHE_PATH` | `/data/cache.sqlite` | кэш ответов; пусто = выключен |
| `CACHE_TTL_DAYS` | `30` | срок хранения кэша |
| `ACCESS_USERS` | — | учётки `логин:пароль,логин2:пароль2`; пусто = вход выключен |
| `SESSION_SECRET` | случайный | ключ подписи cookie (задать, иначе после рестарта всех разлогинит) |
| `SESSION_HOURS` | `12` | срок сессии |
| `CHAT_RATE_PER_HOUR` | `60` | лимит запросов к ассистенту с одного IP |

Временная учётка: `verba` / `verba`. Это заглушка: дальше заменить на персональные учётки или вход через Битрикс24 (OAuth).

## Локально

```bash
cd web
pip install -r requirements.txt
make kb            # пересобрать data/kb.json из ../tools/products.py
OPENAI_API_KEY=... CACHE_PATH=/tmp/verba-cache.sqlite make run   # http://localhost:8080, вход verba/verba
```

## Выкатка в K3S (Helm)

Схема та же, что у fdecraft.ru (репозиторий FDE_forward-deployed-engineer):

- Чарт: `charts/verba` в корне репозитория. `values-prod.yaml` — https://verba.fdecraft.ru, namespace `verba`; `values-dev.yaml` — dev-verba.fdecraft.ru, namespace `dev-verba`. Схема значений `values.schema.json`, проверки `scripts/check-chart.sh`.
- CI (`.github/workflows/ci.yml`): на каждый пуш пересобирает `web/data/kb.json` из `tools/products.py`, проверяет чарт, собирает образ, прогоняет smoke-тест (`scripts/smoke-container.sh`) и публикует проверенный образ в `ghcr.io/didaktikm/verba/web:<stage>-sha-<commit>`.
- Deploy (`.github/workflows/deploy.yml`, запуск вручную, Run workflow на ветке main или dev): берёт образ по digest и делает `helm upgrade --install verba charts/verba --atomic`. Нужен секрет окружения GitHub `KUBE_CONFIG_B64` (kubeconfig с namespace `verba` или `dev-verba`, base64) в environment `production` / `development`.

Чарт **не создаёт секреты**. Один раз в namespace заранее:

```bash
kubectl create namespace verba
# pull из приватного ghcr (токен GitHub с read:packages)
kubectl -n verba create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io --docker-username=didaktikm --docker-password=<GITHUB_TOKEN>
# ключ модели и учётки
kubectl -n verba create secret generic verba-web \
  --from-literal=OPENAI_API_KEY="<ключ>" \
  --from-literal=ACCESS_USERS='verba:verba' \
  --from-literal=SESSION_SECRET="$(openssl rand -hex 32)"
# TLS: сертификат verba-fdecraft-tls выпускает cert-manager (ClusterIssuer letsencrypt-prod), нужна A-запись verba.fdecraft.ru -> IP Traefik
```

Ручная выкатка с машины с доступом к кластеру:

```bash
helm upgrade --install verba charts/verba -n verba -f charts/verba/values-prod.yaml \
  --set-string images.web=ghcr.io/didaktikm/verba/web@sha256:<digest> --atomic --wait
```

Смена ключа модели: пересоздать Secret `verba-web` и `kubectl -n verba rollout restart deploy/web-verba`.

Смена модели без пересборки: `--set llm.model=... --set llm.baseUrl=...` (для OpenAI ещё `llm.systemRole=developer`).

## Что дальше

- Персональные учётки врачей или вход через Битрикс24.
- Журнал рекомендаций (кто, когда, что подтвердил) — только после решения по хранению медицинских данных (152-ФЗ).
- Поиск по формуляру внутри ассистента (RAG), когда позиций станет сильно больше.
