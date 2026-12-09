# -*- coding: utf-8 -*-
"""Импорт базы знаний БАД в Битрикс24 «База знаний 2.0» через REST 3.0 (scope `note`).

По умолчанию работает в режиме проверки (dry-run): ничего не отправляет, только печатает план.
Для реальной загрузки нужен входящий вебхук с правом `note` и флаг --apply.

Примеры:
  python3 tools/import_bitrix24.py                       # план без отправки
  B24_WEBHOOK="https://verba.bitrix24.ru/rest/api/1/abcdef123/" \
  python3 tools/import_bitrix24.py --apply               # создать новую базу знаний «БАД VERBA»
  python3 tools/import_bitrix24.py --apply --collection-id 42   # загрузить в существующую базу

Структура в Битрикс24:
  База знаний «БАД VERBA»
  ├── О базе знаний            (knowledge-base/bad/README.md)
  ├── Руководства
  │   ├── Алгоритм назначения БАД врачом
  │   └── ...
  └── Бренды
      ├── Biogena               (_brand.md)
      │   ├── Biogena 7 Солей Магния®
      │   └── ...
      └── ...

Методы: note.collection.add, note.document.add (fields: collectionId, title, parentId, markdown).
Документация: https://apidocs.bitrix24.com/api-reference/note/index.html
Только стандартная библиотека Python 3.8+.
"""
import argparse, json, os, re, sys, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, "knowledge-base", "bad")
MAX_BYTES = 1_048_576  # лимит поля markdown в note.document.add


def read_md(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    title = text.splitlines()[0].lstrip("# ").strip()
    body = "\n".join(text.splitlines()[1:]).lstrip("\n")
    # относительные ссылки между .md-файлами в Битрикс24 не работают: оставляем только текст ссылки
    body = re.sub(r"\[([^\]]+)\]\((?!https?://)[^)]+\)", r"\1", body)
    assert len(body.encode("utf-8")) < MAX_BYTES, f"{path}: markdown больше 1 МБ"
    return title[:255], body


def plan():
    """Список узлов: (ключ, родитель, путь к файлу или None, заголовок для папок)."""
    nodes = [("about", None, os.path.join(KB, "README.md"), None),
             ("guides", None, None, "Руководства")]
    gdir = os.path.join(KB, "guides")
    for fn in sorted(os.listdir(gdir)):
        nodes.append((f"g:{fn}", "guides", os.path.join(gdir, fn), None))
    nodes.append(("brands", None, None, "Бренды"))
    bdir = os.path.join(KB, "brands")
    for b in sorted(os.listdir(bdir)):
        nodes.append((f"b:{b}", "brands", os.path.join(bdir, b, "_brand.md"), None))
        for fn in sorted(os.listdir(os.path.join(bdir, b))):
            if fn != "_brand.md":
                nodes.append((f"p:{b}/{fn}", f"b:{b}", os.path.join(bdir, b, fn), None))
    return nodes


class B24:
    def __init__(self, webhook, pause):
        self.base = webhook.rstrip("/") + "/"
        self.pause = pause

    def call(self, method, payload, retries=5):
        req = urllib.request.Request(self.base + method, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                time.sleep(self.pause)
                if "error" in data:
                    raise RuntimeError(f"{method}: {data}")
                return data["result"]
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                if e.code in (429, 503) and attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"{method}: HTTP {e.code} {body}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="реально отправить данные (без флага — только план)")
    ap.add_argument("--webhook", default=os.environ.get("B24_WEBHOOK", ""), help="URL вебхука REST 3.0, вида https://<портал>/rest/api/<user_id>/<token>/")
    ap.add_argument("--collection-id", type=int, help="ID существующей базы знаний (иначе будет создана новая)")
    ap.add_argument("--collection-name", default="БАД VERBA")
    ap.add_argument("--pause", type=float, default=0.6, help="пауза между запросами, сек (лимит Битрикс24 ~2 запроса/с)")
    a = ap.parse_args()

    nodes = plan()
    if not a.apply:
        print(f"DRY-RUN: будет создано документов: {len(nodes)} в базе «{a.collection_name}»")
        for key, parent, path, title in nodes:
            t = title or read_md(path)[0]
            depth = 0 if parent is None else (1 if parent in ("guides", "brands") else 2)
            print("  " * depth + "- " + t)
        print("\nДля загрузки: задайте B24_WEBHOOK и запустите с --apply")
        return

    if "/rest/api/" not in a.webhook:
        sys.exit("Нужен вебхук REST 3.0: адрес должен содержать /rest/api/ (см. docs/bitrix24-import.md)")
    b24 = B24(a.webhook, a.pause)
    cid = a.collection_id or b24.call("note.collection.add", {"fields": {"name": a.collection_name}})["item"]["id"]
    print("База знаний id =", cid)
    ids, log = {}, []
    for key, parent, path, title in nodes:
        if path:
            t, md = read_md(path)
        else:
            t, md = title, ""
        fields = {"collectionId": cid, "title": t, "markdown": md}
        if parent:
            fields["parentId"] = ids[parent]
        item = b24.call("note.document.add", {"fields": fields})["item"]
        ids[key] = item["id"]
        log.append({"key": key, "id": item["id"], "title": t})
        print(f"  + {item['id']}: {t}")
    out = os.path.join(ROOT, "data", "bad", f"bitrix24-import-{cid}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"collectionId": cid, "documents": log}, f, ensure_ascii=False, indent=1)
    print("Готово. Журнал:", out)


if __name__ == "__main__":
    main()
