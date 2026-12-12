# web/ — VERBA для врачей (verba.fdecraft.ru)

Отдельный контейнер с внутренним сайтом медицинского курорта VERBA:

| Страница | Что это | Доступ |
|---|---|---|
| `/` | О сервисе: что это и для кого | открыто |
| `/login` | Вход (форма в стиле verbamayr.ru) | открыто |
| `/formulary` | **Каталог БАД**: поиск, фильтр по бренду, карточка с информацией поставщика (состав, режим приёма, предупреждения, хранение) и ссылкой на официальный сайт производителя | после входа |
| `/assistant` | **Ассистент врача**: чат, который подбирает варианты БАД из каталога под пациента и пишет черновик рекомендаций. Слева — история запросов врача («Сегодня», «Вчера»…), поиск по ней, открыть прошлый запрос и ответ, удалить | после входа |
| `/admin` | **Обучение ассистента**: корректировки (указания, как отвечать), включение/выключение, журнал изменений и откат | только администратор |

Ассистент — поддержка решения. Он рекомендует только позиции каталога (с артикулом), берёт дозировку из документации, проверяет противопоказания и взаимодействия и помечает, что должен проверить врач. Решение принимает врач.

## Как устроено

- `app/main.py` — FastAPI: страницы, `/api/products`, `/api/chat` (стриминг ответа модели), вход и сессии.
- `app/prompt.py` — правила ассистента и упаковка каталога в контекст модели. Каталог целиком (83 позиции, ~70 тыс. символов) уходит в системный промпт; провайдеры обычно кэшируют повторяющийся префикс, а одинаковые запросы отдаёт наш собственный кэш ответов.
- `app/static/` — HTML/CSS/JS без сборки. Шрифт Clear Sans (как на verbamayr.ru, лицензия Apache 2.0) лежит локально.
- `data/kb.json` — каталог, сгенерированный из `tools/products.py` (база знаний в корне репозитория) скриптом `tools/export_kb.py`. Данные руками в JSON не правим.

Модель: подходит любой OpenAI-совместимый API (`/v1/chat/completions`). По умолчанию `jun/ext/gpt-6.2-sol` (прокси на OpenAI GPT-6.2 Sol) через `https://agents.ai.atechlab.ru/v1`: ответ около 27 секунд. Замер 09.12.2026 на одном запросе: jun-qwen-3.8 — 5–8 минут, jun-qwen-3.6 — около 1,5 минуты, но окно 32 тыс. токенов и сбои с иероглифами. Переключение на OpenAI GPT-6.2 Sol без пересборки: `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_MODEL=gpt-6.2-sol`, `OPENAI_SYSTEM_ROLE=developer`, `OPENAI_REASONING=medium`.

**Кэш ответов.** Каждый ответ сохраняется в SQLite (`/data/cache.sqlite`, том PVC). Повтор того же запроса (без учёта регистра, лишних пробелов и знаков в конце) отдаётся мгновенно с пометкой «из кэша», без повторного прохода модели по каталогу. В ключ входят модель, версия каталога и версия правил (`PROMPT_VERSION` в `app/prompt.py`), поэтому после обновления базы БАД или правил старые ответы не используются. Кнопка «Пересчитать» под ответом запрашивает модель заново и обновляет кэш. Срок хранения — `CACHE_TTL_DAYS` (30 дней). В кэше лежит текст запросов врачей, поэтому персональные данные пациентов туда вводить нельзя.

Ключ API хранится только в Kubernetes Secret и никогда не попадает в браузер. Переписка не пишется в логи (в логах только расход токенов); ответы сохраняются только в кэше, см. выше.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `OPENAI_API_KEY` | — | ключ API; без него ассистент выключен, каталог работает |
| `OPENAI_BASE_URL` | `https://agents.ai.atechlab.ru/v1` | OpenAI-совместимый endpoint |
| `OPENAI_MODEL` | `jun/ext/gpt-6.2-sol` | модель |
| `OPENAI_SYSTEM_ROLE` | `system` | `developer` для моделей OpenAI |
| `OPENAI_REASONING` | — | `low` / `medium` / `high`, если модель поддерживает |
| `OPENAI_MAX_TOKENS` | `4000` | лимит длины ответа |
| `OPENAI_EXTRA_BODY` | — | JSON, добавляется в каждый запрос к модели; для DeepSeek `{"thinking": {"type": "disabled"}}` |
| `OPENAI_STREAM_USAGE` | `0` | `1` = просить расход токенов в потоке (`stream_options.include_usage`), он пишется в лог |
| `CACHE_PATH` | `/data/cache.sqlite` | кэш ответов; пусто = выключен |
| `CACHE_TTL_DAYS` | `30` | срок хранения кэша |
| `DB_PATH` | `/data/verba.sqlite` | история диалогов и корректировки |
| `ACCESS_ADMINS` | `verbaadmin` | логины администраторов |
| `ACCESS_USERS` | — | учётки `логин:пароль,логин2:пароль2`; пусто = вход выключен |
| `SESSION_SECRET` | случайный | ключ подписи cookie (задать, иначе после рестарта всех разлогинит) |
| `SESSION_HOURS` | `12` | срок сессии |
| `CHAT_RATE_PER_HOUR` | `60` | лимит запросов к ассистенту с одного IP |

Временные учётки: врач `verba`, администратор `verbaadmin` (пароли в Secret `verba-web`, ключ `ACCESS_USERS`; логины администраторов — `admins` в values чарта).

## Обучение ассистента (корректировки)

Администратор добавляет корректировку на странице `/admin` или кнопкой «Поправить ассистента» под любым ответом в чате (тогда к корректировке прикладывается запрос и начало ответа). Активные корректировки сразу добавляются в конец системного промпта, после каталога, и действуют на все следующие запросы. Кэш ответов учитывает набор активных корректировок.

Защиты:
- Правила безопасности (только каталог, не отменять терапию, не назначать без показаний, решает врач) стоят выше корректировок, это прямо сказано модели.
- Перед сохранением корректировка проверяется моделью и словарём опасных формулировок. При конфликте она не сохраняется молча: показывается причина, и применить её можно только явной кнопкой «Всё равно применить» — это фиксируется в журнале.
- Журнал: кто, когда добавил, включил или выключил корректировку. «Откатить сюда» возвращает набор активных корректировок к состоянию на выбранный момент.

## История запросов

Каждый диалог сохраняется в SQLite (`/data/verba.sqlite`, том PVC) под логином врача; другие учётки его не видят. Это медицинские данные: ФИО и другие персональные данные пациентов вводить нельзя (предупреждение есть на странице). Сейчас все врачи работают под общей учёткой `verba` и видят общую историю — персональные учётки решат это. Это заглушка: дальше заменить на персональные учётки или вход через Битрикс24 (OAuth).

## Локально (Mac/Linux), в том числе с DeepSeek

Нужен Python 3.12+ (в образе 3.13). Docker не нужен.

```bash
git clone https://github.com/didaktikm/verba && cd verba/web
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # профиль DeepSeek; впишите OPENAI_API_KEY в .env (файл в .gitignore)
make run                  # http://localhost:8080, вход verba/verba (врач) или verbaadmin/verba2026 (админ)
```

`make run` читает `.env`. Без ключа работает каталог, ассистент выключен. `data/kb.json` уже в репозитории; `make kb` нужен, только если менялся `tools/products.py`.

DeepSeek — OpenAI-совместимый API: `OPENAI_BASE_URL=https://api.deepseek.com`, модель `deepseek-flash` (дёшево и быстро) или `deepseek-v4-pro`. У обеих по умолчанию включён режим рассуждений (thinking): он сильно увеличивает время до первого слова и тратит лимит `OPENAI_MAX_TOKENS`. В `.env.example` он выключен через `OPENAI_EXTRA_BODY`; чтобы сравнить, поставьте `{"thinking": {"type": "enabled"}}` и `OPENAI_MAX_TOKENS=16000`. Кэш ответов разделён по модели и этим параметрам. Вернуться на прежнюю модель — убрать строки DeepSeek из `.env`.

### Замер скорости и проверка галлюцинаций

```bash
make bench LABEL=deepseek-flash                       # 30 случаев из eval/cases.json, напрямую в API
make bench LABEL=deepseek-flash-x3 ARGS="--repeat 3"  # каждый случай 3 раза, для разброса скорости
make bench LABEL=smoke ARGS="--only 01-metsyndrome"   # быстрый прогон одного случая
```

`eval/bench_llm.py` шлёт тот же системный промпт, что и сайт (правила + каталог), и пишет в `eval/results/<label>/`:
- `speed.md` — полное время, время до первого токена (TTFT), токены/с, токены входа и сколько взято из кэша провайдера, обрывы по лимиту;
- `<случай>.md` и `answers.json` — ответы;
- `report.md` — автопроверка `eval/check_eval.py`. Это и есть проверка галлюцинаций по каталогу: артикулы, которых нет в каталоге, строки таблицы без артикула, дозировки с числами не из карточки, рекомендованные запрещённые для случая позиции, пропущенные обязательные предупреждения.

Набор случаев v2 (12.12.2026): 30 случаев под аудиторию VERBA (женщины 45–55, мужчины 55+, детокс, снижение веса, ментальное здоровье), обоснование и источники — `eval/CASES.md`. Прежние 20 случаев — `eval/cases_v1.json`, по ним `check_eval.py` проверяет старые прогоны, поэтому новые результаты со старыми напрямую не сравнивать. Прогон self-hosted Qwen2.5-32B/14B на Kaggle (2×T4, vLLM) — ноутбук `eval/kaggle/verba-qwen-bench.ipynb`.

Эталон для сравнения — прогоны прежней модели `jun/ext/gpt-6.2-sol` в `eval/results/before` и `after-v4` (там же их `report.md`). Автопроверка не заменяет врачебный разбор: медицинскую правильность рассуждений она не оценивает.

Замер через сайт целиком (с кэшем, стримингом и FastAPI): `VERBA_URL=http://localhost:8080 VERBA_LOGIN=verbaadmin VERBA_PASSWORD=verba2026 python3 eval/run_eval.py --label site-deepseek`, затем `check_eval.py`.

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
- Поиск по каталогу внутри ассистента (RAG), когда позиций станет сильно больше.

