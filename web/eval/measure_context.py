#!/usr/bin/env python3
"""Размер системного промпта по случаям: весь каталог против отбора карточек (app/context.py).

    cd web
    python3 eval/measure_context.py                       # только символы
    pip install tokenizers huggingface_hub
    python3 eval/measure_context.py --tokenizer Qwen/Qwen2.5-7B-Instruct --tokenizer deepseek-ai/DeepSeek-V3

Токенизаторы берутся с Hugging Face (tokenizer.json). Это не токенизаторы GPT и Claude: цифры показывают порядок.
Пишет таблицу в Markdown в stdout; --out файл — туда же.
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
sys.path.insert(0, str(WEB))
from app.context import build_index, build_prompt, load_exclusions, load_guides, select  # noqa: E402
from app.prompt import build_system_prompt, load_safety  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(HERE / "cases.json"))
    ap.add_argument("--tokenizer", action="append", default=[], help="репозиторий Hugging Face с tokenizer.json")
    ap.add_argument("--out")
    a = ap.parse_args()

    kb = json.loads((WEB / "data" / "kb.json").read_text(encoding="utf-8"))
    safety = load_safety(WEB / "data" / "safety_notes.json")
    idx = build_index(kb["products"], safety, load_guides(WEB / "data" / "guides.json"), load_exclusions(WEB / "data" / "safety_notes.json"))
    cases = json.loads(Path(a.cases).read_text(encoding="utf-8"))

    toks = []
    for name in a.tokenizer:
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        toks.append((name.split("/")[-1], Tokenizer.from_file(hf_hub_download(name, "tokenizer.json"))))

    def count(text):
        return [len(text)] + [len(t.encode(text).ids) for _, t in toks]

    old = build_system_prompt(kb["products"], safety)  # до изменений: подробные карточки всех позиций
    allsel = select(idx, [])
    allsel.cards, allsel.full = idx.cards, True
    new_full = build_prompt(idx, allsel)
    full_cat = build_prompt(idx, select(idx, [{"role": "user", "content": cases[0]["query"]}]), full_catalog=True)
    rows = []
    for c in cases:
        sel = select(idx, [{"role": "user", "content": c["query"]}])
        rows.append((c["id"], len(sel.cards), len(sel.guides), ",".join(sel.goals), count(build_prompt(idx, sel))))

    cols = ["символов"] + [f"токенов {n}" for n, _ in toks]
    lines = ["| Вариант | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|",
             "| До: все карточки (main) | " + " | ".join(f"{x:,}".replace(",", " ") for x in count(old)) + " |",
             f"| После, полный каталог по умолчанию ({cases[0]['id']}) | " + " | ".join(f"{x:,}".replace(",", " ") for x in count(full_cat)) + " |",
             "| После, отбор, весь каталог (запрос без целей) | " + " | ".join(f"{x:,}".replace(",", " ") for x in count(new_full)) + " |"]
    for label, fn in (("медиана", statistics.median), ("среднее", statistics.mean), ("максимум", max), ("минимум", min)):
        vals = [fn([r[4][i] for r in rows]) for i in range(len(cols))]
        lines.append(f"| После, отбор: {label} по {len(rows)} случаям | " + " | ".join(f"{round(x):,}".replace(",", " ") for x in vals) + " |")
    lines += ["", "| Случай | карточек | разделов | цели | " + " | ".join(cols) + " |", "|---" * (len(cols) + 4) + "|"]
    for cid, n, g, goals, cnt in rows:
        lines.append(f"| {cid} | {n} | {g} | {goals} | " + " | ".join(f"{x:,}".replace(",", " ") for x in cnt) + " |")
    text = "\n".join(lines)
    print(text)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
