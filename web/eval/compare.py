#!/usr/bin/env python3
"""Сравнение нескольких моделей на одном наборе случаев: прогоны по очереди и общая сводка.

    cd web
    python3 eval/compare.py                       # deepseek=.env routerai=.env.routerai
    python3 eval/compare.py deepseek=.env gigachat=.env.gigachat     # свой набор
    make compare

Каждый прогон идёт в чистом окружении: берутся только переменные из своего env-файла,
поэтому настройки одной модели не просачиваются в другую. Прогоны строго по очереди
(у GPT лимит на окно). Нет файла, нет ключа, 429 или неверное имя модели — прогон
помечается в сводке, остальные идут дальше.

Результат: eval/results/compare-<дата-время>/ с summary.md, а внутри по папке на модель
(ответы, speed.md, report.md, log.txt). Ключи в папку не попадают.
"""
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
# имя=env-файл[@модель[|ПЕРЕМЕННАЯ=значение...]]: модель после @ заменяет OPENAI_MODEL из файла
# (один ключ RouterAI на несколько моделей), после | — доп. переменные только для этого прогона.
# Вручную через MODELS: deepseek=.env, gpt=.env.gpt, gigachat=.env.gigachat, sonnet=.env.routerai.
DEFAULT = ["haiku=.env.routerai@anthropic/claude-haiku-5.5|OPENAI_MAX_TOKENS=8000",
           "gemini-flash=.env.routerai@google/gemini-3-flash|OPENAI_MAX_TOKENS=8000",
           "qwen-flash=.env.routerai@qwen/qwen3.8-flash",
           "gpt-mini=.env.routerai@openai/gpt-5-mini|OPENAI_REASONING=low|OPENAI_MAX_TOKENS=8000",
           "deepseek-pro=.env.routerai@deepseek/deepseek-v4-pro"]


def run_logged(cmd, log, env=None):
    with open(log, "a", encoding="utf-8") as f:
        f.write("$ " + " ".join(cmd[-4:]) + "\n")
        p = subprocess.Popen(cmd, cwd=WEB, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        tail = []
        for line in p.stdout:
            sys.stdout.write("  " + line)
            sys.stdout.flush()
            f.write(line)
            tail = (tail + [line.rstrip()])[-5:]
        return p.wait(), tail


def clean_env():
    keep = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE") if k in os.environ}
    keep.setdefault("LANG", "ru_RU.UTF-8")
    return keep


def parse_report(path):
    """report.md -> {id: (title, [замечания])}"""
    out, cur = {}, None
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\S+) — (.*)$", line)
        if m:
            cur = m.group(1)
            out[cur] = (m.group(2), [])
        elif cur and line.startswith("- ⚠️"):
            out[cur][1].append(line[4:].strip())
    return out


def med(xs, nd=1):
    xs = [x for x in xs if x is not None]
    return f"{statistics.median(xs):.{nd}f}" if xs else "—"


def rng(xs):
    xs = [x for x in xs if x is not None]
    return f"{min(xs):.1f}–{max(xs):.1f}" if xs else "—"


def main():
    specs = sys.argv[1:] or DEFAULT
    stamp = time.strftime("%Y%m%d-%H%M")
    out = HERE / "results" / f"compare-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in specs:
        name, _, envfile = spec.partition("=")
        envfile, _, model_override = envfile.partition("@")
        label = f"compare-{stamp}/{name}"
        d = HERE / "results" / label
        d.mkdir(parents=True, exist_ok=True)
        log = d / "log.txt"
        r = {"name": name, "env": envfile, "dir": d, "status": "ok", "note": ""}
        rows.append(r)
        print(f"\n=== {name} ({envfile}) ===", flush=True)
        if not (WEB / envfile).exists():
            r.update(status="пропущен", note=f"нет файла web/{envfile}")
            print("  " + r["note"])
            continue
        env = clean_env()
        model_override, *extra_vars = model_override.split("|") if model_override else ("",)
        code, tail = run_logged(["bash", "-c", 'set -a; . "./$1"; set +a; if [ -n "$3" ]; then export OPENAI_MODEL="$3"; fi; '
                                 'shift 3; for kv in "$@"; do export "$kv"; done; exec python3 eval/bench_llm.py --label "$_label"',
                                 "_", envfile, label, model_override, *extra_vars], log, {**env, "_label": label})
        if code != 0 or not (d / "answers.json").exists():
            r.update(status="не запустился", note=" ".join(t for t in tail if t)[-300:])
            continue
        run_logged([sys.executable, "eval/check_eval.py", str(d)], log)
    write_summary(out, rows)
    print(f"\nГотово: {out}/summary.md")


def write_summary(out, rows):
    for r in rows:
        a = r["dir"] / "answers.json"
        r["meta"] = json.loads(a.read_text(encoding="utf-8")) if a.exists() else {}
        r["report"] = parse_report(r["dir"] / "report.md")
        runs = r["meta"].get("runs", [])
        ok = [x for x in runs if not x.get("error")]
        r["ok"], r["runs"] = ok, runs
        if r["status"] == "ok" and runs and not ok:
            r.update(status="все запросы с ошибкой", note=(runs[0].get("error") or "")[:300])
        elif r["status"] == "ok" and len(ok) < len(runs):
            r["note"] = f"ошибок {len(runs) - len(ok)} из {len(runs)}: " + (next(x["error"] for x in runs if x.get("error")) or "")[:200]
    done = [r for r in rows if r["meta"]]
    L = [f"# Сравнение моделей · {time.strftime('%Y-%m-%d %H:%M')}", ""]

    L += ["## Прогоны", "", "| Модель | Статус | model | Параметры | Промпт | Каталог | Хэш промпта |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        m = r["meta"]
        L.append(f"| {r['name']} | {r['status']} | {m.get('model', '—')} | `{json.dumps(m.get('extra_body', {}), ensure_ascii=False)}` | "
                 f"{m.get('prompt_version', '—')} | {m.get('kb', '—')} | {m.get('system_sha', '—')} |")
    same = {(r["meta"].get("prompt_version"), r["meta"].get("kb"), r["meta"].get("system_sha")) for r in done}
    L += ["", "Промпт и каталог у всех прогонов одинаковые." if len(same) <= 1 else
          "⚠️ Прогоны шли на разных версиях промпта или каталога — сравнение не честное.", ""]
    notes = [f"- **{r['name']}**: {r['status']}. {r['note']}" for r in rows if r["note"] or r["status"] != "ok"]
    if notes:
        L += ["## Ошибки и пропуски", ""] + notes + [""]

    L += ["## Скорость", "", "| Модель | Ответов | Время, медиана, с | Время, мин–макс, с | До 1-го токена, с | Ток/с | Токенов в ответе |",
          "|---|---|---|---|---|---|---|"]
    for r in done:
        ok = r["ok"]
        col = lambda k: [x.get(k) for x in ok]  # noqa: E731
        L.append(f"| {r['name']} | {len(ok)}/{len(r['runs'])} | {med(col('seconds'))} | {rng(col('seconds'))} | {med(col('ttft'))} | "
                 f"{med(col('tokens_per_s'), 0)} | {med(col('completion_tokens'), 0)} |")

    L += ["", "## Автопроверка", "", "| Модель | Случаев без замечаний | Всего замечаний |", "|---|---|---|"]
    for r in done:
        rep = r["report"]
        L.append(f"| {r['name']} | {sum(1 for _, w in rep.values() if not w)}/{len(rep)} | {sum(len(w) for _, w in rep.values())} |")
    ids = sorted({i for r in done for i in r["report"]})
    L += ["", "| Случай | " + " | ".join(r["name"] for r in done) + " |", "|---|" + "---|" * len(done)]
    for i in ids:
        title = next((r["report"][i][0] for r in done if i in r["report"]), "")
        cells = []
        for r in done:
            w = r["report"].get(i, (None, None))[1]
            cells.append("—" if w is None else ("✓" if not w else f"⚠️ {len(w)}"))
        L.append(f"| {i} {title[:40]} | " + " | ".join(cells) + " |")
    L += ["", "## Замечания по случаям", ""]
    for i in ids:
        lines = [f"- **{r['name']}**: {w}" for r in done for w in r["report"].get(i, ("", []))[1]]
        if lines:
            L += [f"### {i}", ""] + lines + [""]
    L += ["Ответы целиком — в папках моделей рядом (файлы <случай>.md). Автопроверка не заменяет врачебный разбор."]
    (out / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--summary":  # пересобрать сводку по готовой папке
        d = Path(sys.argv[2]).resolve()
        rows = [{"name": p.name, "env": "", "dir": p, "status": "ok", "note": ""} for p in sorted(d.iterdir()) if p.is_dir()]
        write_summary(d, rows)
        print(d / "summary.md")
    else:
        main()
