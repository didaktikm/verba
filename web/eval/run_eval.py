#!/usr/bin/env python3
"""Прогон набора клинических случаев через рабочий сайт ассистента.

Запуск (нужен доступ к сайту; логин и пароль администратора — из переменных окружения, в файлы не пишутся):
    VERBA_LOGIN=... VERBA_PASSWORD=... python3 web/eval/run_eval.py --label before
    python3 web/eval/check_eval.py web/eval/results/before

Каждый запрос идёт с refresh=true (мимо кэша). Созданные диалоги удаляются из истории.
Только стандартная библиотека Python.
"""
import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.getenv("VERBA_URL", "https://verba.fdecraft.ru"))
    ap.add_argument("--label", required=True, help="папка результатов: results/<label>")
    ap.add_argument("--only", nargs="*", help="id случаев")
    a = ap.parse_args()
    login, pw = os.getenv("VERBA_LOGIN"), os.getenv("VERBA_PASSWORD")
    if not login or not pw:
        sys.exit("Задайте VERBA_LOGIN и VERBA_PASSWORD")
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(a.url + "/login", data=urllib.parse.urlencode({"username": login, "password": pw, "next": "/assistant"}).encode(), timeout=30)
    me = json.loads(op.open(a.url + "/api/me", timeout=30).read())
    if not me.get("user"):
        sys.exit("Вход не удался")
    status = json.loads(op.open(a.url + "/api/status", timeout=30).read())
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if a.only:
        cases = [c for c in cases if c["id"] in a.only]
    out = HERE / "results" / a.label
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for c in cases:
        body = json.dumps({"messages": [{"role": "user", "content": c["query"]}], "refresh": True}).encode()
        req = urllib.request.Request(a.url + "/api/chat", data=body, headers={"Content-Type": "application/json"})
        t = time.time()
        err, text, conv = None, "", None
        try:
            with op.open(req, timeout=600) as r:
                conv = r.headers.get("X-Conversation-Id")
                text = r.read().decode("utf-8")
        except Exception as e:  # noqa: BLE001
            err = str(e)
        dt = round(time.time() - t, 1)
        if conv:
            try:
                op.open(urllib.request.Request(f"{a.url}/api/history/{conv}", method="DELETE"), timeout=30)
            except Exception:  # noqa: BLE001
                pass
        print(f"{c['id']}: {dt} c, {len(text)} симв.{' ОШИБКА ' + err if err else ''}", flush=True)
        results.append({"id": c["id"], "seconds": dt, "error": err, "answer": text})
        (out / f"{c['id']}.md").write_text(f"# {c['title']}\n\n**Запрос:** {c['query']}\n\n---\n\n{text}\n", encoding="utf-8")
    prev = out / "answers.json"
    if a.only and prev.exists():
        old = json.loads(prev.read_text(encoding="utf-8"))["results"]
        ids = {r["id"] for r in results}
        results = [r for r in old if r["id"] not in ids] + results
        results.sort(key=lambda r: r["id"])
    meta = {"label": a.label, "url": a.url, "model": status.get("model"), "kb": status.get("kb_generated_at"), "prompt_version": status.get("prompt_version"),
            "run_at": time.strftime("%Y-%m-%d %H:%M"), "results": results}
    (out / "answers.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
