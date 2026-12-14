#!/usr/bin/env python3
"""Конвертирует products.py (база знаний БАД) в data/kb.json для веб-приложения.

Использование:
    python3 tools/export_kb.py <путь к products.py> [<куда писать kb.json>] [<data/bad/images.json>] [<knowledge-base/bad/guides>]

Если передан images.json (его ведёт база знаний), к позициям добавляются фото
упаковок: файлы копируются в data/images/ рядом с kb.json, в JSON пишется поле image.

products.py готовится отдельно (папка kb/ репозитория или
/mnt/project-files/verba-bad-kb/build/products.py). Мы не правим данные,
только переносим их в JSON и добавляем служебный id.

Если передана папка руководств (knowledge-base/bad/guides), её Markdown-файлы как есть
пишутся в guides.json рядом с kb.json. Ассистент режет их на разделы по заголовкам
(app/context.py) и подставляет в контекст только разделы по целям запроса.
"""
import importlib.util
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def slugify(p, i):
    base = p.get("sku") or str(i)
    return re.sub(r"[^0-9A-Za-z_-]", "", base) or str(i)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "data" / "kb.json"
    images = load_images(Path(sys.argv[3]).resolve()) if len(sys.argv) > 3 else {}
    img_dir = out.parent / "images"
    if images:
        shutil.rmtree(img_dir, ignore_errors=True)
        img_dir.mkdir(parents=True)

    spec = importlib.util.spec_from_file_location("verba_products", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    items, seen = [], set()
    for i, p in enumerate(mod.P):
        pid = slugify(p, i)
        while pid in seen:
            pid += "x"
        seen.add(pid)
        item = {k: v for k, v in p.items()}
        item["id"] = pid
        item["sources"] = [{"title": s[0], "detail": s[1]} for s in p.get("sources", [])]
        item["enriched"] = [{"fields": e[0], "source": e[1]} for e in p.get("enriched", [])]
        img = images.get(p.get("title")) or images.get(("sku", p.get("sku")))
        item["image"], item["image_source"], item["image_note"] = "", "", ""
        if img and img["path"].is_file():
            name = img["path"].name
            shutil.copyfile(img["path"], img_dir / name)
            item["image"] = f"/images/{name}"
            item["image_source"] = img.get("label", "")
            item["image_note"] = img.get("note", "")
        items.append(item)

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_file": src.name,
        "brands": getattr(mod, "BRANDS", {}),
        "products": items,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(items)} позиций, фото у {sum(1 for i in items if i['image'])} -> {out}")
    if len(sys.argv) > 4:
        export_guides(Path(sys.argv[4]).resolve(), out.parent / "guides.json")


def export_guides(src: Path, out: Path):
    files = [{"name": f.name, "text": f.read_text(encoding="utf-8")} for f in sorted(src.glob("*.md"))]
    out.write_text(json.dumps({"source": "knowledge-base/bad/guides", "files": files}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"{len(files)} руководств -> {out}")


def load_images(path: Path) -> dict:
    """images.json: {slug: {sku, title, file, label, note?}}; file — путь от корня репозитория."""
    root = path.parent.parent.parent  # data/bad/images.json -> корень репозитория
    data = json.loads(path.read_text(encoding="utf-8"))
    by, sku_count = {}, {}
    for v in data.values():
        sku_count[v.get("sku")] = sku_count.get(v.get("sku"), 0) + 1
    for v in data.values():
        entry = dict(v, path=(root / v["file"]).resolve())
        if v.get("title"):
            by[v["title"]] = entry
        if v.get("sku") and sku_count[v["sku"]] == 1:
            by[("sku", v["sku"])] = entry
    return by


if __name__ == "__main__":
    main()
