# -*- coding: utf-8 -*-
"""Импорт базы знаний БАД в Битрикс24 «База знаний 2.0» через REST 3.0 (scope `note`).

Режимы (подробно: docs/bitrix24-import.md):
  python3 tools/import_bitrix24.py                         план, ничего не отправляет (dry-run)
  python3 tools/import_bitrix24.py --check                 проверить вебхук и права, показать базы знаний
  python3 tools/import_bitrix24.py --apply                 первая загрузка: новая база «БАД VERBA»
  python3 tools/import_bitrix24.py --apply --collection-id 42      первая загрузка в существующую базу
  python3 tools/import_bitrix24.py --update data/bad/bitrix24-import-42.json   обновить без дублей
  python3 tools/import_bitrix24.py --verify data/bad/bitrix24-import-42.json   сверить портал с журналом
  python3 tools/import_bitrix24.py --rollback data/bad/bitrix24-import-42.json --yes   удалить загруженное (в корзину)

Адрес вебхука берётся из переменной окружения B24_WEBHOOK или параметра --webhook,
вид: https://<портал>/rest/api/<user_id>/<код>/   (обязательно /rest/api/ — это REST 3.0).

Структура в Битрикс24:
  База знаний «БАД VERBA»
  ├── База знаний: БАД курорта VERBA   (knowledge-base/bad/README.md)
  ├── Руководства → 4 документа
  └── Бренды → 14 брендов → 83 карточки (с фото упаковок)

Журнал загрузки (data/bad/bitrix24-import-<ID базы>.json) пишется после каждого документа.
Он нужен для обновления, сверки и отката — храните его.
Только стандартная библиотека Python 3.8+.
"""
import argparse, base64, hashlib, json, os, re, sys, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, "knowledge-base", "bad")
MAX_BYTES = 1_048_576  # лимит поля markdown
IMG_RE = re.compile(r"^!\[[^\]]*\]\((?!https?://)([^)]+)\)[ \t]*$", re.M)
IMG_MARK = "{{IMAGE:%s}}"


def read_md(path):
    """(заголовок, markdown с метками {{IMAGE:n}}, [пути к картинкам])."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    title = text.splitlines()[0].lstrip("# ").strip()
    body = "\n".join(text.splitlines()[1:]).lstrip("\n")
    images = []

    def _img(m):
        images.append(os.path.normpath(os.path.join(os.path.dirname(path), m.group(1))))
        return IMG_MARK % (len(images) - 1)
    body = IMG_RE.sub(_img, body)
    # относительные ссылки между .md-файлами в Битрикс24 не работают: оставляем только текст ссылки
    body = re.sub(r"\[([^\]]+)\]\((?!https?://)[^)]+\)", r"\1", body)
    assert len(body.encode("utf-8")) < MAX_BYTES, f"{path}: markdown больше 1 МБ"
    return title[:255], body, images


def plan():
    """Список узлов: (ключ, ключ родителя, путь к файлу или None, заголовок папки)."""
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
        if "/rest/api/" not in webhook:
            sys.exit("Нужен вебхук REST 3.0: адрес вида https://<портал>/rest/api/<user_id>/<код>/ "
                     "(задайте B24_WEBHOOK или --webhook; см. docs/bitrix24-import.md, шаг 2)")
        self.base = webhook.rstrip("/") + "/"
        self.pause = pause

    def call(self, method, payload, retries=5):
        data = json.dumps(payload).encode("utf-8")
        for attempt in range(retries):
            req = urllib.request.Request(self.base + method, data=data,
                                         headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    res = json.loads(r.read().decode("utf-8"))
                time.sleep(self.pause)
                if "error" in res:
                    raise RuntimeError(f"{method}: {json.dumps(res['error'], ensure_ascii=False)}")
                return res["result"]
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"{method}: HTTP {e.code} {body[:500]}")
            except urllib.error.URLError as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"{method}: сеть недоступна ({e.reason})")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Log:
    def __init__(self, path, data):
        self.path, self.data = path, data
        self.by_key = {d["key"]: d for d in data["documents"]}

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            return cls(path, json.load(f))

    def put(self, entry):
        if entry["key"] in self.by_key:
            self.by_key[entry["key"]].update(entry)
        else:
            self.data["documents"].append(entry)
            self.by_key[entry["key"]] = entry
        self.save()

    def save(self):
        self.data["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


def put_images(b24, doc_id, md, images, old_files, width, no_images):
    """Загружает изменившиеся картинки, вставляет [[image fileId=...]] вместо меток. -> (markdown, files)."""
    files = []
    for i, ip in enumerate(images):
        mark = IMG_MARK % i
        if no_images or not os.path.exists(ip):
            md = md.replace(mark + "\n", "").replace(mark, "")
            continue
        h = sha(ip)
        old = next((f for f in old_files if f.get("sha") == h), None)
        if old:
            asset = old["asset"]
        else:
            with open(ip, "rb") as f:
                content = base64.b64encode(f.read()).decode("ascii")
            fi = b24.call("note.file.add", {"documentId": doc_id, "fileName": os.path.basename(ip),
                                            "fileContent": content})["item"]
            asset = fi["assetMarkdown"].replace("]]", f" width={width:g} align=right]]", 1)
            old = {"id": fi["id"], "sha": h, "name": os.path.basename(ip), "asset": asset}
        md = md.replace(mark, asset)
        files.append(old)
    return md, files


def strip_marks(md):
    return re.sub(r"\{\{IMAGE:\d+\}\}\n*", "", md)


def sync(b24, log, nodes, a, update):
    created = updated = same = 0
    for n, (key, parent, path, title) in enumerate(nodes, 1):
        t, md, images = read_md(path) if path else (title, "", [])
        prev = log.by_key.get(key)
        if prev and update:
            final, files = put_images(b24, prev["id"], md, images, prev.get("files", []), a.image_width, a.no_images)
            digest = hashlib.sha256((t + "\n" + final).encode("utf-8")).hexdigest()
            if digest == prev.get("digest"):
                same += 1
                continue
            b24.call("note.document.update", {"id": prev["id"], "fields": {"title": t, "markdown": final}})
            log.put({"key": key, "title": t, "files": files, "digest": digest})
            updated += 1
            print(f"  ~ [{n}/{len(nodes)}] {prev['id']}: {t}")
            continue
        if prev:  # первая загрузка, но документ уже есть в журнале (повторный запуск после сбоя)
            same += 1
            continue
        fields = {"collectionId": log.data["collectionId"], "title": t, "markdown": strip_marks(md)}
        if parent:
            fields["parentId"] = log.by_key[parent]["id"]
        doc_id = b24.call("note.document.add", {"fields": fields})["item"]["id"]
        log.put({"key": key, "id": doc_id, "parent": parent, "title": t})
        final, files = put_images(b24, doc_id, md, images, [], a.image_width, a.no_images)
        if files:
            b24.call("note.document.update", {"id": doc_id, "fields": {"markdown": final}})
        digest = hashlib.sha256((t + "\n" + final).encode("utf-8")).hexdigest()
        log.put({"key": key, "files": files, "digest": digest})
        created += 1
        print(f"  + [{n}/{len(nodes)}] {doc_id}: {t}" + (f" (+{len(files)} фото)" if files else ""))
    gone = [d for d in log.data["documents"] if d["key"] not in {k for k, *_ in nodes}]
    print(f"Создано: {created}, обновлено: {updated}, без изменений: {same}.")
    if gone:
        print("В журнале есть документы, которых больше нет в репозитории (удалите вручную, если нужно):")
        for d in gone:
            print(f"  - {d['id']}: {d['title']}")


def tree_ids(b24, cid):
    res = b24.call("note.document.tree.list", {"collectionId": cid})
    ids, stack = {}, list(res.get("items", []))
    while stack:
        node = stack.pop()
        ids[node["id"]] = node
        stack.extend(node.get("children") or [])
    return ids


def verify(b24, log):
    cid = log.data["collectionId"]
    ids = tree_ids(b24, cid)
    docs = log.data["documents"]
    missing = [d for d in docs if d["id"] not in ids]
    wrong_parent = [d for d in docs if d["id"] in ids and d.get("parent")
                    and ids[d["id"]].get("parentId") != log.by_key[d["parent"]]["id"]]
    extra = [i for i in ids if i not in {d["id"] for d in docs}]
    photos = sum(len(d.get("files", [])) for d in docs)
    print(f"База {cid}: на портале документов {len(ids)}, в журнале {len(docs)}, фото в журнале {photos}.")
    for d in missing:
        print(f"  НЕТ НА ПОРТАЛЕ: {d['id']} {d['title']}")
    for d in wrong_parent:
        print(f"  ДРУГОЙ РОДИТЕЛЬ: {d['id']} {d['title']}")
    if extra:
        print(f"  Документов, которых нет в журнале (добавлены вручную): {len(extra)}")
    ok = not missing and not wrong_parent and len(docs) == len(plan())
    print("Сверка: OK" if ok else "Сверка: есть расхождения (см. выше)")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="проверить вебхук и права, показать доступные базы знаний")
    g.add_argument("--apply", action="store_true", help="первая загрузка")
    g.add_argument("--update", metavar="ЖУРНАЛ", help="обновить уже загруженную базу по журналу (без дублей)")
    g.add_argument("--verify", metavar="ЖУРНАЛ", help="сверить портал с журналом")
    g.add_argument("--rollback", metavar="ЖУРНАЛ", help="удалить загруженное в корзину Битрикс24 (нужен --yes)")
    ap.add_argument("--yes", action="store_true", help="подтвердить --rollback")
    ap.add_argument("--webhook", default=os.environ.get("B24_WEBHOOK", ""),
                    help="URL вебхука REST 3.0: https://<портал>/rest/api/<user_id>/<код>/")
    ap.add_argument("--collection-id", type=int, help="ID существующей базы знаний (иначе будет создана новая)")
    ap.add_argument("--collection-name", default="БАД VERBA")
    ap.add_argument("--no-images", action="store_true", help="не загружать фото упаковок")
    ap.add_argument("--image-width", type=float, default=35, help="ширина фото в карточке, %% ширины документа (10–70)")
    ap.add_argument("--pause", type=float, default=0.6, help="пауза между запросами, сек")
    a = ap.parse_args()
    nodes = plan()

    if not (a.check or a.apply or a.update or a.verify or a.rollback):
        nimg = sum(len(read_md(p)[2]) for _, _, p, _ in nodes if p)
        print(f"DRY-RUN: документов {len(nodes)}, фото упаковок {0 if a.no_images else nimg}, база «{a.collection_name}»")
        for key, parent, path, title in nodes:
            t = title or read_md(path)[0]
            depth = 0 if parent is None else (1 if parent in ("guides", "brands") else 2)
            print("  " * depth + "- " + t)
        print("\nДальше: задайте B24_WEBHOOK и запустите с --check, затем с --apply (см. docs/bitrix24-import.md)")
        return

    b24 = B24(a.webhook, a.pause)
    try:
        if a.check:
            res = b24.call("note.collection.list", {})
            items = res.get("items", res if isinstance(res, list) else [])
            print("Вебхук работает, права на Базу знаний 2.0 есть.")
            print(f"Доступные базы знаний ({len(items)}):")
            for c in items:
                print(f"  ID {c.get('id')}: {c.get('name') or c.get('title')}")
            return

        if a.apply:
            if a.collection_id:
                cid, own = a.collection_id, False
                b24.call("note.collection.get", {"id": cid})
            else:
                cid, own = b24.call("note.collection.add", {"fields": {"name": a.collection_name}})["item"]["id"], True
                print(f"Создана база знаний «{a.collection_name}», ID {cid}")
            path = os.path.join(ROOT, "data", "bad", f"bitrix24-import-{cid}.json")
            if os.path.exists(path):
                log = Log.load(path)
                print(f"Журнал {path} уже есть: дозагружаю то, чего в нём нет (дубли не создаются).")
            else:
                log = Log(path, {"collectionId": cid, "createdCollection": own, "portal": a.webhook.split("/rest/")[0],
                                 "started": time.strftime("%Y-%m-%d %H:%M:%S"), "documents": []})
                log.save()
            sync(b24, log, nodes, a, update=False)
            print("Журнал:", path)
            verify(b24, log)
            return

        log = Log.load(a.update or a.verify or a.rollback)
        if a.update:
            sync(b24, log, nodes, a, update=True)
            verify(b24, log)
        elif a.verify:
            sys.exit(0 if verify(b24, log) else 1)
        elif a.rollback:
            cid = log.data["collectionId"]
            roots = [d for d in log.data["documents"] if not d.get("parent")]
            what = (f"всю базу знаний ID {cid}" if log.data.get("createdCollection")
                    else f"{len(roots)} корневых документа(ов) с вложенными в базе ID {cid}")
            if not a.yes:
                sys.exit(f"Будет удалено в корзину: {what}. Корзина хранит 30 дней. Повторите с --yes.")
            if log.data.get("createdCollection"):
                b24.call("note.collection.delete", {"id": cid})
            else:
                for d in roots:
                    b24.call("note.document.delete", {"id": d["id"]})
            log.data["rolledBack"] = time.strftime("%Y-%m-%d %H:%M:%S")
            log.save()
            print(f"Удалено в корзину: {what}. Восстановить можно в разделе «Корзина» Базы знаний 2.0.")
    except RuntimeError as e:
        msg = str(e)
        hint = ""
        if "ACCESS" in msg.upper() or "insufficient_scope" in msg or "INVALID_CREDENTIALS" in msg.upper():
            hint = ("\nПодсказка: у вебхука нет права `note` или у его автора нет доступа к Базе знаний 2.0 "
                    "(по умолчанию она открыта только администраторам). См. docs/bitrix24-import.md, «Частые ошибки».")
        elif "NOT_FOUND" in msg.upper() or "ERROR_METHOD_NOT_FOUND" in msg.upper():
            hint = "\nПодсказка: проверьте, что в адресе есть /rest/api/ и что на портале включена База знаний 2.0."
        sys.exit(f"Ошибка: {msg}{hint}")


if __name__ == "__main__":
    main()
