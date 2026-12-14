#!/usr/bin/env python3
"""Замер скорости и качества модели напрямую, без сайта.

Берёт тот же системный промпт, что и ассистент: правила + перечень всех позиций + карточки, отобранные
под каждый случай (app/context.py) при --select или CONTEXT_SELECT=1; по умолчанию карточки всех позиций, как на сайте,
прогоняет клинические случаи из cases.json через OpenAI-совместимый API и пишет результаты
в формате run_eval.py, чтобы их проверил check_eval.py (артикулы, дозировки, запреты = галлюцинации).

    cd web
    set -a; . ./.env; set +a          # OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODEL, OPENAI_EXTRA_BODY
    python3 eval/bench_llm.py --label deepseek-flash
    python3 eval/check_eval.py eval/results/deepseek-flash

или одной командой: make bench LABEL=deepseek-flash

GigaChat (Сбер): вместо OPENAI_API_KEY задайте GIGACHAT_AUTH_KEY (ключ авторизации из личного кабинета).
Скрипт сам получает токен доступа через OAuth (живёт 30 минут, обновляется на ходу), шлёт запросы
в GIGACHAT_BASE_URL (по умолчанию https://gigachat.devices.sberbank.ru/api/v1) и доверяет сертификату
Минцифры из GIGACHAT_CA_BUNDLE. Список доступных моделей: python3 eval/bench_llm.py --list-models

Метрики на каждый случай: время до первого токена ответа (TTFT), до первого токена вообще
(включая рассуждения thinking-моделей), полное время, токены ответа и рассуждений из usage,
скорость генерации (токены / время после первого токена). Итог — speed.md рядом с ответами.
Ключ берётся только из переменной окружения и никуда не пишется. Только стандартная библиотека Python.
"""
import argparse
import hashlib
import json
import os
import ssl
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
sys.path.insert(0, str(WEB))
from app.context import INDEX_VERSION, clean_answer, draft_guard, base_prompt, build_index, build_prompt, full_base_prompt, load_rules, load_guides, select  # noqa: E402
from app.prompt import PROMPT_VERSION, load_safety  # noqa: E402


SSL_CTX = None  # для GigaChat: системные сертификаты + корневой сертификат Минцифры


def ssl_context():
    global SSL_CTX
    if SSL_CTX is None:
        SSL_CTX = ssl.create_default_context()
        ca = os.getenv("GIGACHAT_CA_BUNDLE", "").strip()
        if ca:
            SSL_CTX.load_verify_locations(os.path.expanduser(ca))
    return SSL_CTX


class GigaChatAuth:
    """Ключ авторизации -> токен доступа на 30 минут (OAuth Сбера). Ключ и токен никуда не пишутся."""

    def __init__(self, auth_key, scope, url):
        self.auth_key, self.scope, self.url = auth_key, scope, url
        self.token, self.expires = None, 0.0

    def __call__(self):
        if self.token and time.time() < self.expires - 120:
            return self.token
        body = urllib.parse.urlencode({"scope": self.scope}).encode()
        last = None
        for scheme in ("Basic", "Bearer"):  # в разных версиях документации ключ передают с разной схемой
            req = urllib.request.Request(self.url, data=body, headers={
                "Authorization": f"{scheme} {self.auth_key}", "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as r:
                    d = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
                if e.code not in (400, 401):
                    break
        else:
            sys.exit(f"GigaChat OAuth не выдал токен: {last}. Проверьте GIGACHAT_AUTH_KEY и GIGACHAT_SCOPE.")
        if "access_token" not in d:
            sys.exit(f"GigaChat OAuth не выдал токен: {last or d}")
        self.token = d["access_token"]
        exp = d.get("expires_at") or 0
        self.expires = exp / 1000 if exp > 1e11 else (exp or time.time() + 1800)
        return self.token


def stream_chat(base_url, key, payload, timeout):
    if callable(key):
        key = key()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    t0 = time.perf_counter()
    first_any = first_content = None
    parts, reasoning, usage, finish = [], [], None, None
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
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


def list_models(base, key):
    req = urllib.request.Request(base.rstrip("/") + "/models",
                                 headers={"Authorization": f"Bearer {key() if callable(key) else key}"})
    with urllib.request.urlopen(req, timeout=60, context=ssl_context()) as r:
        for m in json.loads(r.read()).get("data", []):
            print("  " + str(m.get("id")))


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
    ap.add_argument("--list-models", action="store_true", help="показать модели, доступные по ключу, и выйти")
    ap.add_argument("--select", action="store_true", help="отбор карточек по случаю (CONTEXT_SELECT=1); по умолчанию полный каталог")
    a = ap.parse_args()

    giga_key = os.getenv("GIGACHAT_AUTH_KEY", "").strip()
    if giga_key:
        key = GigaChatAuth(giga_key, os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS").strip(),
                           os.getenv("GIGACHAT_OAUTH_URL", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"))
        base = os.getenv("GIGACHAT_BASE_URL", "https://gigachat.devices.sberbank.ru/api/v1")
        model = os.getenv("GIGACHAT_MODEL", "GigaChat-3-Ultra")
    else:
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            sys.exit("Задайте OPENAI_API_KEY или GIGACHAT_AUTH_KEY (например, в web/.env)")
        base = os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com")
        model = os.getenv("OPENAI_MODEL", "deepseek-flash")
    if a.list_models:
        list_models(base, key)
        return
    role = os.getenv("OPENAI_SYSTEM_ROLE", "system")
    max_tokens = int(os.getenv("OPENAI_MAX_TOKENS", "6000"))
    extra = json.loads(os.getenv("OPENAI_EXTRA_BODY", "").strip() or "{}")
    reasoning = os.getenv("OPENAI_REASONING", "").strip()

    kb_path = Path(os.getenv("KB_PATH", WEB / "data" / "kb.json"))
    kb = json.loads(kb_path.read_text(encoding="utf-8"))
    idx = build_index(kb["products"], load_safety(kb_path.parent / "safety_notes.json"), load_guides(kb_path.parent / "guides.json"),
                      load_rules(kb_path.parent / "safety_notes.json"))
    full = not a.select and os.getenv("CONTEXT_SELECT", "0") != "1"  # как на сайте: по умолчанию полный каталог
    system = full_base_prompt(idx) if full else base_prompt(idx)  # неизменная часть, для отпечатка в answers.json

    def system_for(query: str) -> str:
        sel = select(idx, [{"role": "user", "content": query}])
        return build_prompt(idx, sel, full_catalog=full)
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if a.only:
        cases = [c for c in cases if c["id"] in a.only]
    out = HERE / "results" / a.label
    out.mkdir(parents=True, exist_ok=True)
    print(f"{model} @ {base} · extra={json.dumps(extra, ensure_ascii=False)} · {len(cases)} случаев × {a.repeat} · "
          f"неизменная часть промпта {len(system)} симв., карточки — по случаю", flush=True)

    results, runs = [], []
    for c in cases:
        last = None
        for i in range(a.repeat):
            payload = {"model": model, "stream": True, "max_tokens": max_tokens,
                       "messages": [{"role": role, "content": system_for(c["query"])}, {"role": "user", "content": c["query"]}]}
            if not giga_key:  # GigaChat сам присылает usage в последнем событии потока
                payload["stream_options"] = {"include_usage": True}
            if reasoning:
                payload["reasoning_effort"] = reasoning
            payload.update(extra)
            err = None
            try:
                m = stream_chat(base, key, payload, a.timeout)
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
                if e.code == 404 and "model" in err.lower():  # неверное имя модели: дальше гнать бессмысленно
                    print(f"{err}\nМодели «{model}» нет по этому ключу на {base}. Доступные:", flush=True)
                    list_models(base, key)
                    sys.exit("Впишите одно из имён выше в GIGACHAT_MODEL (или OPENAI_MODEL) и запустите снова.")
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
        # Как на сайте: черновик для пациента чистит код (app/context.py clean_answer); сырой ответ — в raw_answer.
        answer, removed = clean_answer(m["answer"], draft_guard(idx, [{"role": "user", "content": c["query"]}]))
        if removed:
            print(f"  черновик: убрано {', '.join(removed)}", flush=True)
        m = {**m, "answer": answer}
        results.append({"id": c["id"], "seconds": round(m["total"], 1), "error": err, "answer": answer,
                        "draft_removed": removed, **({"raw_answer": last[0]["answer"]} if removed else {})})
        (out / f"{c['id']}.md").write_text(f"# {c['title']}\n\n**Запрос:** {c['query']}\n\n---\n\n{m['answer']}\n", encoding="utf-8")

    prev = out / "answers.json"
    if a.only and prev.exists():  # дозапуск части случаев: остальные ответы и замеры берём из прошлого прогона
        old = json.loads(prev.read_text(encoding="utf-8"))
        ids = {r["id"] for r in results}
        results = sorted([r for r in old.get("results", []) if r["id"] not in ids] + results, key=lambda r: r["id"])
        runs = sorted([r for r in old.get("runs", []) if r["id"] not in ids] + runs, key=lambda r: (r["id"], r["try"]))
    meta = {"label": a.label, "url": base, "model": model, "extra_body": extra, "kb": kb.get("generated_at"),
            "prompt_version": PROMPT_VERSION, "context": "full" if full else INDEX_VERSION,
            "system_sha": hashlib.sha256(system.encode()).hexdigest()[:12], "max_tokens": max_tokens, "reasoning": reasoning, "run_at": time.strftime("%Y-%m-%d %H:%M"), "results": results, "runs": runs}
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
