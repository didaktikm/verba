#!/usr/bin/env python3
"""Замер скорости и качества модели напрямую, без сайта.

Берёт тот же системный промпт, что и ассистент (правила + каталог из data/kb.json + safety_notes.json),
прогоняет клинические случаи из cases.json через OpenAI-совместимый API и пишет результаты
в формате run_eval.py, чтобы их проверил check_eval.py (артикулы, дозировки, запреты = галлюцинации).

    cd web
    set -a; . ./.env; set +a          # OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODEL, OPENAI_EXTRA_BODY
    python3 eval/bench_llm.py --label deepseek-flash
    python3 eval/check_eval.py eval/results/deepseek-flash

или одной командой: make bench LABEL=deepseek-flash

Метрики на каждый случай: время до первого токена ответа (TTFT), до первого токена вообще
(включая рассуждения thinking-моделей), полное время, токены ответа и рассуждений из usage,
скорость генерации (токены / время после первого токена). Итог — speed.md рядом с ответами.
Ключ берётся только из переменной окружения и никуда не пишется. Только стандартная библиотека Python.
"""
import argparse
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
sys.path.insert(0, str(WEB))
from app.prompt import PROMPT_VERSION, build_system_prompt, load_safety  # noqa: E402


def stream_chat(base_url, key, payload, timeout):
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    t0 = time.perf_counter()
    first_any = first_content = None
    parts, reasoning, usage, finish = [], [], None, None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                ev = json.loads(data)
            except json.JSONDecodeError:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                rc, c = d.get("reasoning_content"), d.get("content")
                now = time.perf_counter() - t0
                if (rc or c) and first_any is None:
                    first_any = now
                if rc:
                    reasoning.append(rc)
                if c:
                    if first_content is None:
                        first_content = now
                    parts.append(c)
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
    total = time.perf_counter() - t0
    return {"answer": "".join(parts), "reasoning_chars": len("".join(reasoning)), "usage": usage, "finish": finish,
            "ttft": first_content, "first_token": first_any, "total": total}


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def fmt(x, nd=1):
    return "—" if x is None else f"{x:.{nd}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, help="папка результатов: eval/results/<label>")
    ap.add_argument("--only", nargs="*", help="id случаев")
    ap.add_argument("--repeat", type=int, default=1, help="сколько раз прогнать каждый случай (для разброса скорости)")
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()

    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        sys.exit("Задайте OPENAI_API_KEY (например, в web/.env)")
    base = os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    model = os.getenv("OPENAI_MODEL", "deepseek-flash")
    role = os.getenv("OPENAI_SYSTEM_ROLE", "system")
    max_tokens = int(os.getenv("OPENAI_MAX_TOKENS", "4000"))
    extra = json.loads(os.getenv("OPENAI_EXTRA_BODY", "").strip() or "{}")
    reasoning = os.getenv("OPENAI_REASONING", "").strip()

    kb_path = Path(os.getenv("KB_PATH", WEB / "data" / "kb.json"))
    kb = json.loads(kb_path.read_text(encoding="utf-8"))
    system = build_system_prompt(kb["products"], load_safety(kb_path.parent / "safety_notes.json"))
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if a.only:
        cases = [c for c in cases if c["id"] in a.only]
    out = HERE / "results" / a.label
    out.mkdir(parents=True, exist_ok=True)
    print(f"{model} @ {base} · extra={json.dumps(extra, ensure_ascii=False)} · {len(cases)} случаев × {a.repeat} · "
          f"системный промпт {len(system)} симв.", flush=True)

    results, runs = [], []
    for c in cases:
        last = None
        for i in range(a.repeat):
            payload = {"model": model, "stream": True, "max_tokens": max_tokens,
                       "stream_options": {"include_usage": True},
                       "messages": [{"role": role, "content": system}, {"role": "user", "content": c["query"]}]}
            if reasoning:
                payload["reasoning_effort"] = reasoning
            payload.update(extra)
            err = None
            try:
                m = stream_chat(base, key, payload, a.timeout)
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
                m = {"answer": "", "usage": None, "finish": None, "ttft": None, "first_token": None, "total": 0, "reasoning_chars": 0}
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"
                m = {"answer": "", "usage": None, "finish": None, "ttft": None, "first_token": None, "total": 0, "reasoning_chars": 0}
            u = m["usage"] or {}
            out_tok = u.get("completion_tokens")
            r_tok = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
            gen_time = m["total"] - (m["first_token"] or 0)
            tps = out_tok / gen_time if out_tok and gen_time > 0 else None
            run = {"id": c["id"], "try": i + 1, "seconds": round(m["total"], 2), "ttft": m["ttft"] and round(m["ttft"], 2),
                   "first_token": m["first_token"] and round(m["first_token"], 2), "prompt_tokens": u.get("prompt_tokens"),
                   "cached_tokens": u.get("prompt_cache_hit_tokens", (u.get("prompt_tokens_details") or {}).get("cached_tokens")),
                   "completion_tokens": out_tok, "reasoning_tokens": r_tok, "tokens_per_s": tps and round(tps, 1),
                   "finish": m["finish"], "chars": len(m["answer"]), "error": err}
            runs.append(run)
            print(f"{c['id']} #{i + 1}: {fmt(m['total'])} с, TTFT {fmt(m['ttft'])} с, {out_tok or '?'} ток., "
                  f"{fmt(tps)} ток/с, finish={m['finish']}{' ОШИБКА ' + err if err else ''}", flush=True)
            last = (m, err)
        m, err = last
        results.append({"id": c["id"], "seconds": round(m["total"], 1), "error": err, "answer": m["answer"]})
        (out / f"{c['id']}.md").write_text(f"# {c['title']}\n\n**Запрос:** {c['query']}\n\n---\n\n{m['answer']}\n", encoding="utf-8")

    prev = out / "answers.json"
    if a.only and prev.exists():  # дозапуск части случаев: остальные ответы и замеры берём из прошлого прогона
        old = json.loads(prev.read_text(encoding="utf-8"))
        ids = {r["id"] for r in results}
        results = sorted([r for r in old.get("results", []) if r["id"] not in ids] + results, key=lambda r: r["id"])
        runs = sorted([r for r in old.get("runs", []) if r["id"] not in ids] + runs, key=lambda r: (r["id"], r["try"]))
    meta = {"label": a.label, "url": base, "model": model, "extra_body": extra, "kb": kb.get("generated_at"),
            "prompt_version": PROMPT_VERSION, "run_at": time.strftime("%Y-%m-%d %H:%M"), "results": results, "runs": runs}
    (out / "answers.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    ok = [r for r in runs if not r["error"]]
    col = lambda k: [r[k] for r in ok if r[k] is not None]  # noqa: E731
    lines = [f"# Скорость: {a.label}", "", f"Модель: {model} · {base} · параметры: `{json.dumps(extra, ensure_ascii=False)}` · "
             f"промпт {PROMPT_VERSION} · {meta['run_at']}", "",
             f"Запросов: {len(runs)}, ошибок: {len(runs) - len(ok)}, обрезано по лимиту токенов: {sum(1 for r in ok if r['finish'] == 'length')}", "",
             "| Метрика | медиана | p90 | мин | макс |", "|---|---|---|---|---|"]
    for k, name in (("seconds", "Полное время, с"), ("ttft", "До первого токена ответа, с"), ("first_token", "До первого токена (с рассуждениями), с"),
                    ("tokens_per_s", "Скорость генерации, ток/с"), ("completion_tokens", "Токенов в ответе"),
                    ("reasoning_tokens", "Из них рассуждения"), ("prompt_tokens", "Токенов во входе"), ("cached_tokens", "Из них из кэша провайдера")):
        xs = col(k)
        if xs:
            nd = 0 if "tokens" in k else 1
            lines.append(f"| {name} | {fmt(statistics.median(xs), nd)} | {fmt(pct(xs, .9), nd)} | {fmt(min(xs), nd)} | {fmt(max(xs), nd)} |")
    lines += ["", "| Случай | попытка | время, с | TTFT, с | ток. | ток/с | finish |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['id']} | {r['try']} | {r['seconds']} | {fmt(r['ttft'])} | {r['completion_tokens'] or '—'} | {fmt(r['tokens_per_s'])} | "
              f"{r['error'] and 'ошибка' or r['finish']} |" for r in runs]
    (out / "speed.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:16]))
    print(f"\nОтветы: {out}\nДальше: python3 eval/check_eval.py {out}")


if __name__ == "__main__":
    main()
