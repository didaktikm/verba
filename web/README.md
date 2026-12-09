# web/ — VERBA для врачей (verba.fdcraft.ru)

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

Модель: подходит любой OpenAI-совместимый API (`/v1/chat/completions`). По умолчанию `jun-qwen-3.8` через `https://agents.ai.atechlab.ru/v1`. Переключение на OpenAI GPT-6.2 Sol без пересборки: `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_MODEL=gpt-6.2-sol`, `OPENAI_SYSTEM_ROLE=developer`, `OPENAI_REASONING=medium`.

**Кэш ответов.** Каждый ответ сохраняется в SQLite (`/data/cache.sqlite`, том PVC). Повтор того же запроса (без учёта регистра, лишних пробелов и знаков в конце) отдаётся мгновенно с пометкой «из кэша», без повторного прохода модели по формуляру. В ключ входят модель, версия формуляра и версия правил (`PROMPT_VERSION` в `app/prompt.py`), поэтому после обновления базы БАД или правил старые ответы не используются. Кнопка «Пересчитать» под ответом запрашивает модель заново и обновляет кэш. Срок хранения — `CACHE_TTL_DAYS` (30 дней). В кэше лежит текст запросов врачей, поэтому персональные данные пациентов туда вводить нельзя.

Ключ API хранится только в Kubernetes Secret и никогда не попадает в браузер. Переписка не пишется в логи (в логах только расход токенов); ответы сохраняются только в кэше, см. выше.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `OPENAI_API_KEY` | — | ключ API; без него ассистент выключен, формуляр работает |
| `OPENAI_BASE_URL` | `https://agents.ai.atechlab.ru/v1` | OpenAI-совместимый endpoint |
| `OPENAI_MODEL` | `jun-qwen-3.8` | модель |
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

## Выкатка в K3S

Образ собирает GitHub Actions (`.github/workflows/web-image.yml`) в `ghcr.io/didaktikm/verba-web` при каждом пуше в `web/` или `tools/products.py`. Вручную: `make push`.

Один раз:

```bash
kubectl apply -f deploy/k8s/00-namespace.yaml
# доступ к приватному ghcr (токен GitHub с правом read:packages)
kubectl -n verba create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io --docker-username=didaktikm --docker-password=<GITHUB_TOKEN>
# ключ API и учётки (см. deploy/secret.example.yaml)
kubectl -n verba create secret generic verba-web \
  --from-literal=OPENAI_API_KEY="<ключ>" \
  --from-literal=ACCESS_USERS='verba:verba' \
  --from-literal=SESSION_SECRET="$(openssl rand -hex 32)"
```

Дальше:

```bash
kubectl apply -f deploy/k8s/
kubectl -n verba rollout restart deploy/verba-web
```

DNS: A-запись `verba.fdcraft.ru` на внешний IP кластера. TLS выдаёт cert-manager (`ClusterIssuer letsencrypt-prod`); если у вас другой issuer или ingress-контроллер, поправьте `deploy/k8s/20-ingress.yaml`.

## Что дальше

- Персональные учётки врачей или вход через Битрикс24.
- Журнал рекомендаций (кто, когда, что подтвердил) — только после решения по хранению медицинских данных (152-ФЗ).
- Поиск по формуляру внутри ассистента (RAG), когда позиций станет сильно больше.
