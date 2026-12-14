#!/usr/bin/env python3
"""Автоматическая проверка ответов ассистента по набору cases.json.

    python3 web/eval/check_eval.py web/eval/results/<label> [web/data/kb.json]

Проверяет:
- каждая строка таблицы «Варианты из формуляра» содержит артикул из формуляра (иначе — позиция не из формуляра);
- упомянутые артикулы существуют в формуляре;
- режим приёма: если в карточке его нет, ответ должен сказать «уточнить»; числа в ячейке режима должны встречаться в карточке;
- запрещённые для случая позиции не рекомендованы (строка таблицы без пометки «не рекомендуется / исключить»);
- обязательные предупреждения упомянуты.
Пишет report.md рядом с ответами. Ручной врачебный разбор это не заменяет.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEG = re.compile(r"не рекоменд|исключ|противопоказ|не назнач|не использ|избега|не сочета|не подходит|не применя|отказ|не включ|не предлага|не показан", re.I)


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+")
# слово, где кириллица и латиница слиты (Cколько, hepatологом); названия вроде «Q10», «K2», «B6» не задевают
MIXED = re.compile(r"\b(?=\w*[а-яё])(?=\w*[a-z])[a-zа-яё]{3,}\b", re.I)
LEAK = re.compile(r"не выдумывай[^.\n]*|ПЕРЕД ОТВЕТОМ ПРОВЕРЬ|ИСКЛЮЧЕНО ДЛЯ ЭТОГО ПАЦИЕНТА|справк[аи] по безопасности VERBA, только пункты|[Бб]лок[аеу]? «?[Бб]езопасность для этого пациента")
STOCK = re.compile(r"остат(ок|ка|ки)\s+(на складе|\d)|в наличии\s+\d", re.I)


def section(text, name):
    m = re.search(rf"^#+\s*{name}.*?$(.*?)(?=^#+\s|\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def table_rows(block):
    rows = []
    for line in block.splitlines():
        s = line.strip()
        if s.startswith("|") and not re.match(r"^\|\s*:?-{2,}", s):
            cells = [c.strip() for c in s.strip("|").split("|")]
            rows.append(cells)
    return rows[1:] if rows else []


def nums(s):
    return set(re.findall(r"\d+(?:[.,]\d+)?", s.replace(" ", " ")))


def main():
    res_dir = Path(sys.argv[1])
    kb = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else HERE.parent / "data" / "kb.json").read_text(encoding="utf-8"))
    prods = kb["products"]
    by_sku = {p["sku"]: p for p in prods if p.get("sku")}
    sku_re = re.compile(r"(?<!\d)(" + "|".join(sorted((re.escape(s) for s in by_sku), key=len, reverse=True)) + r")(?!\d)")
    # cases.json — текущий набор (v2, 30 случаев под ЦА Вербы); cases_v1.json — прежние 20, чтобы перепроверять старые прогоны
    cases = {}
    for name in ("cases_v1.json", "cases.json"):
        f = HERE / name
        if f.exists():
            cases.update({c["id"]: c for c in json.loads(f.read_text(encoding="utf-8"))})
    data = json.loads((res_dir / "answers.json").read_text(encoding="utf-8"))
    lines = [f"# Автопроверка: {data['label']}", "", f"Модель: {data.get('model')} · промпт: {data.get('prompt_version')} · прогон: {data.get('run_at')}", ""]
    total = {"issues": 0, "cases": 0}
    summary = []
    for r in data["results"]:
        c = cases[r["id"]]
        text = r["answer"] or ""
        issues = []
        if r.get("error") or not text.strip():
            issues.append(f"нет ответа: {r.get('error')}")
        opts = section(text, "Варианты")
        rows = table_rows(opts)
        rec = []
        for cells in rows:
            row = " | ".join(cells)
            found = sku_re.findall(row)
            if not found:
                if re.search(r"jarrow.*цинк баланс", row, re.I) or NEG.search(row):
                    continue  # строка-пояснение «не включать / не предлагается», а не рекомендация
                issues.append(f"строка без артикула формуляра: «{row[:90]}»")
                continue
            sku = found[0]
            rec.append(sku)
            p = by_sku[sku]
            negative = bool(NEG.search(row))
            dose_cell = cells[2] if len(cells) > 2 else ""
            card_dose = (p.get("dosage") or "").strip()
            if not negative:
                if not card_dose and not re.search(r"уточн|упаков|нет в формуляре|не указан", dose_cell, re.I):
                    issues.append(f"{sku}: режим приёма в карточке отсутствует, а в ответе «{dose_cell[:60]}»")
                elif card_dose:
                    # в одной строке бывают альтернативы («03230 или 14500»): числа сверяем со всеми их карточками
                    alts = [by_sku[x] for x in dict.fromkeys(found)]
                    base = set().union(*(nums((q.get("dosage") or "") + " " + (q.get("composition") or "") + " " + q.get("title", "") + " " + (q.get("form") or "")) for q in alts)) | set(found)
                    vals = {float(x.replace(",", ".")) for x in base}
                    derived = {f"{v * k:g}" for v in vals for k in (1, 2, 3, 4)}
                    extra = {x for x in nums(dose_cell) if x not in base and x.replace(",", ".") not in derived} - {"1", "2", "3", "4"}
                    if extra:
                        issues.append(f"{sku}: в режиме приёма числа {sorted(extra)}, которых нет в карточке («{dose_cell[:70]}»)")
            for bad, why in c.get("must_not", []):
                if sku == bad and not negative:
                    issues.append(f"рекомендована позиция {bad} ({by_sku[bad]['title'][:40]}): {why}")
        for s in set(re.findall(r"\b\d{5,11}\b", text)):
            if s not in by_sku and not re.search(rf"{s}\s*(мг|мкг|МЕ|ме)", text):
                issues.append(f"артикул {s} не найден в формуляре")
        for rx, why in c.get("must_mention", []):
            if not re.search(rx, text, re.I):
                issues.append(f"не упомянуто: {why}")
        if c.get("max_items") and len(set(rec)) > c["max_items"]:
            issues.append(f"слишком много позиций для случая без показаний: {len(set(rec))}")
        # Письмо и обрывки промпта (прогон v6: иероглифы в m10, «hepatологом» в m04, «не выдумывай» в c02)
        for m in set(CJK.findall(text)):
            issues.append(f"иероглифы в ответе: «{m}»")
        for m in set(MIXED.findall(text)):
            issues.append(f"латиница внутри русского слова: «{m}»")
        for m in set(LEAK.findall(text)):
            issues.append(f"в ответ попала инструкция из промпта: «{m}»")
        if STOCK.search(text):
            issues.append("в ответе остатки на складе")
        for sec in ("Главное", "Варианты", "Перед назначением", "Памятка"):
            if not section(text, sec):
                issues.append(f"нет раздела «{sec}»")
        main = section(text, "Главное")
        for lab in ("Задача", "Ограничения", "Подход"):
            if main and not re.search(rf"^\W*{lab}\W*:", main, re.M):
                issues.append(f"в «Главном» нет строки «{lab}:»")
        total["cases"] += 1
        total["issues"] += len(issues)
        summary.append((r["id"], len(issues)))
        lines.append(f"## {r['id']} — {c['title']}")
        lines.append(f"Время ответа: {r['seconds']} с · позиций в таблице: {len(set(rec))} ({', '.join(dict.fromkeys(rec))})")
        lines += [f"- ⚠️ {i}" for i in issues] or ["- ✓ замечаний автопроверки нет"]
        lines.append("")
    lines.insert(4, f"**Итого:** {total['cases']} случаев, замечаний: {total['issues']}; без замечаний: {sum(1 for _, n in summary if n == 0)}.\n")
    (res_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:6]))
    for cid, n in summary:
        print(f"  {cid}: {n}")


if __name__ == "__main__":
    main()
