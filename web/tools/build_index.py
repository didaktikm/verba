#!/usr/bin/env python3
"""Выгружает индекс чанков ассистента в data/index.json — чтобы его можно было посмотреть и проверить глазами.

    cd web && python3 tools/build_index.py      # или make kb (вызывается после export_kb.py)

Сам сайт строит тот же индекс при старте (app/context.py: build_index) из data/kb.json,
data/safety_notes.json и data/guides.json, так что index.json — справка, а не источник.
Тест tests/test_context.py сверяет файл с тем, что строит код: если поменяли каталог,
заметки по безопасности, руководства или словарь целей и не пересобрали — тест упадёт.
"""
import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WEB))
from app.context import GOAL_TITLES, INDEX_VERSION, build_index, load_rules, load_guides  # noqa: E402
from app.prompt import load_safety  # noqa: E402


def index_dict() -> dict:
    data = WEB / "data"
    kb = json.loads((data / "kb.json").read_text(encoding="utf-8"))
    idx = build_index(kb["products"], load_safety(data / "safety_notes.json"), load_guides(data / "guides.json"),
                      load_rules(data / "safety_notes.json"))
    chunk = lambda c: {"id": c.id, "kind": c.kind, "sku": c.sku, "brand": c.brand, "title": c.title,  # noqa: E731
                       "section": c.section, "goals": list(c.goals), "chars": len(c.text)}
    return {
        "index_version": INDEX_VERSION,
        "kb_generated_at": kb.get("generated_at"),
        "goals": {k: {"title": GOAL_TITLES.get(k, k), "chunks": [c.id for c in v]} for k, v in sorted(idx.by_goal.items())},
        "brands": {b: [c.id for c in v] for b, v in sorted(idx.by_brand.items())},
        "sku": {s: c.id for s, c in sorted(idx.by_sku.items())},
        "conditions": {k: t for k, (t, _) in idx.rules.conditions.items()},
        "conditional_clauses": len(idx.rules.clauses),
        "exclusions": [{"group": g, "when": list(w), "skus": list(skus), "reason": r} for w, skus, g, r in idx.rules.exclusions],
        "chunks": [chunk(c) for c in idx.cards + idx.guides],
    }


def main():
    out = WEB / "data" / "index.json"
    d = index_dict()
    out.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(d['chunks'])} чанков, целей {len(d['goals'])}, брендов {len(d['brands'])} -> {out}")


if __name__ == "__main__":
    main()
