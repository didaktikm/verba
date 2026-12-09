# -*- coding: utf-8 -*-
"""Генератор базы знаний БАД (Markdown + CSV + JSON) из tools/products.py.

Запуск:  python3 tools/build_kb.py   (из корня репозитория)
"""
import csv, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from products import P, BRANDS  # noqa: E402

KB = os.path.join(ROOT, "knowledge-base", "bad")
DATA = os.path.join(ROOT, "data", "bad")
DOCS = os.path.join(ROOT, "docs")

TRANS = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                 ["a","b","v","g","d","e","e","zh","z","i","y","k","l","m","n","o","p","r","s","t","u","f","h","ts","ch","sh","sch","","y","","e","yu","ya"]))

def slug(s):
    s = s.lower()
    s = "".join(TRANS.get(c, c) for c in s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:70].strip("-")

FIELDS = [("form", "Форма выпуска"), ("composition", "Состав"), ("dosage", "Способ применения и дозировка"),
          ("indications", "Показания / область применения"), ("contraindications", "Противопоказания и предупреждения"),
          ("storage", "Условия хранения")]
KEY = ["composition", "dosage", "indications", "contraindications", "storage"]
IMAGES = {}
_ij = os.path.join(DATA, "images.json")
if os.path.exists(_ij):
    with open(_ij, encoding="utf-8") as _f:
        IMAGES = json.load(_f)

DISCLAIMER = "> БАД. Не является лекарственным средством. Назначение — по решению врача VERBA; материал для внутреннего использования персоналом."

def page(p):
    L = [f"# {p['title']}", "", DISCLAIMER, ""]
    img = IMAGES.get(slug(p["title"]))
    has_img = bool(img) and os.path.exists(os.path.join(ROOT, img["file"]))
    if has_img:
        L += [f"![{p['title']}](../../images/{os.path.basename(img['file'])})", ""]
    L += ["| Поле | Значение |", "|---|---|",
          f"| Артикул VERBA | {p['sku'] or '— (нет в Excel)'} |",
          f"| Название в учёте | {p['name'].strip()} |",
          f"| Бренд | {p['brand']} |",
          f"| Группа / поставщик | {p['group']} |",
          f"| Тип | {'Средство гигиены (не БАД)' if p['not_bad'] else 'БАД'} |"]
    if p["price"]:
        L.append(f"| Цена (лист назначения, 21.10.2025) | {p['price']} |")
    if p["goals"]:
        L.append(f"| Цели назначения в VERBA | {p['goals']} |")
    L.append("")
    for k, h in FIELDS:
        v = p[k].strip()
        L += [f"## {h}", "", v if v else "_Нет данных в источниках — см. раздел «Пробелы»._", ""]
    L += ["## Источники", ""]
    for s, _ in p["sources"]:
        L.append(f"- {s}")
    if has_img:
        L.append(f"- Фото упаковки: {img['label']}" + (f" — {img['note']}" if img.get("note") else ""))
    if p["enriched"]:
        L += ["", "### Дополнено из внешних источников", ""]
        for f, s in p["enriched"]:
            L.append(f"- **{f}** — {s}")
    gaps = [h for k, h in FIELDS if k in KEY and not p[k].strip()]
    if p["notes"] or gaps or not has_img:
        L += ["", "## Пробелы и замечания", ""]
        if gaps:
            L.append("- Нет данных: " + ", ".join(gaps).lower() + ".")
        if not has_img:
            L.append("- Нет фото упаковки: в материалах VERBA его нет, на официальном сайте бренда не найдено.")
        for n in p["notes"]:
            L.append(f"- {n}")
    return "\n".join(L) + "\n"

def main():
    for d in (KB, DATA, DOCS):
        os.makedirs(d, exist_ok=True)
    brands = {}
    for p in P:
        brands.setdefault(p["brand"], []).append(p)
        p["slug"] = slug(p["title"])
        p["path"] = f"{slug(p['brand'])}/{p['slug']}.md"
    # product pages + brand pages
    for b, items in brands.items():
        bd = os.path.join(KB, "brands", slug(b))
        os.makedirs(bd, exist_ok=True)
        with open(os.path.join(bd, "_brand.md"), "w", encoding="utf-8") as f:
            f.write(f"# {b}\n\n{BRANDS.get(b, '')}\n\n## Позиции в ассортименте VERBA ({len(items)})\n\n")
            for p in items:
                f.write(f"- [{p['title']}]({p['slug']}.md) — арт. {p['sku'] or '—'}\n")
        for p in items:
            with open(os.path.join(bd, p["slug"] + ".md"), "w", encoding="utf-8") as f:
                f.write(page(p))
    # goals index
    goals = {}
    for p in P:
        for g in [x.strip() for x in p["goals"].split(";") if x.strip()]:
            key = re.sub(r"\s*\(.*$", "", g)
            goals.setdefault(key, []).append((g, p))
    with open(os.path.join(KB, "guides", "po-celyam.md") if os.path.isdir(os.path.join(KB, "guides")) else os.path.join(KB, "po-celyam.md"), "w", encoding="utf-8") as f:
        f.write("# БАД по целям гостя\n\nСобрано автоматически из поля «Цели назначения» карточек (источник — «Стандартизация БАДы по целям заезда 11.11.2023»).\n\n")
        for k in sorted(goals):
            f.write(f"## {k}\n\n")
            for g, p in goals[k]:
                f.write(f"- [{p['title']}](../brands/{p['path']}) — {g}\n")
            f.write("\n")
    # index
    with open(os.path.join(KB, "README.md"), "w", encoding="utf-8") as f:
        f.write("# База знаний: БАД курорта VERBA\n\n" + DISCLAIMER + "\n\n")
        f.write(f"Позиций: **{len(P)}**, брендов: **{len(brands)}**.\n\n## Руководства\n\n")
        for fn, t in [("algoritm-naznacheniya.md", "Алгоритм назначения БАД врачом"), ("standartizaciya-po-celyam.md", "Стандартизация назначений по целям заезда"),
                      ("po-celyam.md", "БАД по целям гостя (указатель)"), ("probiotiki-rekomendacii.md", "Про-, пре-, син- и метабиотики: рекомендации НСОИМ и РГА")]:
            f.write(f"- [{t}](guides/{fn})\n")
        f.write("\n## Бренды\n\n")
        for b, items in brands.items():
            f.write(f"### [{b}](brands/{slug(b)}/_brand.md)\n\n")
            for p in items:
                f.write(f"- [{p['title']}](brands/{p['path']})\n")
            f.write("\n")
    # data
    for p in P:
        im = IMAGES.get(p["slug"])
        p["image"] = im["file"] if im and os.path.exists(os.path.join(ROOT, im["file"])) else ""
        p["image_source"] = im["label"] if p["image"] else ""
    cols = ["sku","title","name","brand","group","form","composition","dosage","indications","contraindications","storage","price","stock_xls","stock_ln","goals","not_bad","path","image","image_source"]
    with open(os.path.join(DATA, "catalog.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cols + ["missing_fields","enriched_from","sources","notes"])
        for p in P:
            miss = [k for k in KEY if not p[k].strip()]
            w.writerow([p[c] for c in cols] + [",".join(miss), " | ".join(s for _, s in p["enriched"]), " | ".join(s for s, _ in p["sources"]), " | ".join(p["notes"])])
    with open(os.path.join(DATA, "products.json"), "w", encoding="utf-8") as f:
        json.dump(P, f, ensure_ascii=False, indent=1)
    # gaps report
    with open(os.path.join(DOCS, "bad-gaps.md"), "w", encoding="utf-8") as f:
        f.write("# Пробелы в данных по БАД\n\nЧто нужно запросить у поставщиков / снять с упаковок. Сформировано автоматически.\n\n")
        f.write("| Артикул | Позиция | Нет данных | Замечания |\n|---|---|---|---|\n")
        for p in P:
            miss = [h for k, h in FIELDS if k in KEY and not p[k].strip()]
            if miss or p["notes"]:
                f.write(f"| {p['sku'] or '—'} | {p['title']} | {', '.join(miss) or '—'} | {' '.join(p['notes']).replace('|','/') or '—'} |\n")
        full = sum(1 for p in P if all(p[k].strip() for k in KEY))
        f.write(f"\nЗаполнены все 5 ключевых полей: {full} из {len(P)} позиций.\n")
        noimg = [p for p in P if not p["image"]]
        f.write(f"\n## Нет фото упаковки ({len(noimg)} из {len(P)})\n\n")
        for p in noimg:
            f.write(f"- {p['sku'] or '—'} — {p['title']}" + ("" if IMAGES.get(p["slug"]) else " (не найдено ни в материалах VERBA, ни на официальном сайте)") + "\n")
    print(f"OK: {len(P)} позиций, {len(brands)} брендов, с фото: {sum(1 for p in P if p['image'])}")

if __name__ == "__main__":
    main()
