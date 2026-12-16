# Ветки и выкатка

В репозитории две долгоживущие ветки:

- `main` — production. Из неё выкатывается https://verba.fdecraft.ru.
- `dev` — единственная ветка разработки. Из неё выкатывается https://dev-verba.fdecraft.ru.

Все остальные ветки временные: живут, пока задача не влита, потом удаляются. На GitHub включено автоматическое удаление ветки после merge PR.

## Обычная задача

1. Ответвиться от свежего `dev`: `git switch dev && git pull --ff-only && git switch -c feature/краткое-имя`.
2. Сделать изменения, закоммитить и открыть PR в `dev`. PR запускает CI: юнит-тесты, пересборку каталога, проверку Helm-чарта, сборку образа и smoke-тест.
3. После зелёного CI влить PR в `dev`. Push в `dev` собирает проверенный образ с тегом `dev-sha-<commit>` и обновляет `dev`-алиас.
4. Когда изменения проверены, открыть PR `dev → main` и влить его. Push в `main` собирается как `prod-sha-<commit>` и `latest`.
5. Выкатить: GitHub → Actions → **Deploy web by digest** → Run workflow → ветка `main` (для прода) или `dev` (для dev-стенда). Workflow сам берёт digest образа из точного SHA ветки.
6. После релиза влить `main` обратно в `dev`, чтобы ветки не разъезжались.

## Hotfix

1. Ветка от `main`: `git switch main && git pull --ff-only && git switch -c fix/краткое-имя`.
2. PR в `main`, зелёный CI, merge и деплой с `main`.
3. Перенести тот же коммит в `dev` (merge или cherry-pick) и удалить hotfix-ветку.

## Что запускается автоматически

- `.github/workflows/ci.yml` — на каждый PR и push в `main` или `dev`. PR-сборки ничего не публикуют; push в `main`/`dev` после успешного теста публикует образ в GHCR.
- `.github/workflows/deploy.yml` — только вручную (`workflow_dispatch`). Ветка даёт окружение и namespace: `main` → production/`verba`, `dev` → development/`dev-verba`. Подать произвольный тег или digest через форму нельзя.

Логика веток зашита в оба workflow: старый алиас `Dev` удалён, используйте только `dev`. Прямые push в долгоживущие ветки не используйте — изменения должны пройти PR и CI. Автоматического деплоя после merge нет: после успешного CI образ нужно выкатить вручную через **Deploy web by digest**.
