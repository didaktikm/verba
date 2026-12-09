#!/usr/bin/env python3
"""Конвертирует products.py (база знаний БАД) в data/kb.json для веб-приложения.

Использование:
    python3 tools/export_kb.py <путь к products.py> [<куда писать kb.json>]

products.py готовится отдельно (папка kb/ репозитория или
/mnt/project-files/verba-bad-kb/build/products.py). Мы не правим данные,
только переносим их в JSON и добавляем служебный id.
"""
import importlib.util
import json
import re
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
        items.append(item)

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_file": src.name,
        "brands": getattr(mod, "BRANDS", {}),
        "products": items,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(items)} позиций -> {out}")


if __name__ == "__main__":
    main()
