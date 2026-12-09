"""VERBA для врачей: формуляр БАД и ИИ-ассистент.

Переменные окружения:
  Любой OpenAI-совместимый провайдер (/chat/completions):
  OPENAI_API_KEY      ключ (без него ассистент выключен, формуляр работает)
  OPENAI_BASE_URL     по умолчанию https://agents.ai.atechlab.ru/v1
  OPENAI_MODEL        по умолчанию jun-qwen-3.8 (для OpenAI: gpt-6.2-sol)
  OPENAI_REASONING    reasoning_effort (low|medium|high); пусто = не передавать
  OPENAI_SYSTEM_ROLE  system (по умолчанию) или developer (для моделей OpenAI)
  OPENAI_MAX_TOKENS   лимит длины ответа, по умолчанию 4000
  CACHE_PATH          SQLite-кэш ответов, по умолчанию /data/cache.sqlite; пусто = без кэша
  CACHE_TTL_DAYS      срок жизни кэша, по умолчанию 30
  ACCESS_USERS        учётки через запятую, "логин:пароль,логин2:пароль2" (временная заглушка до SSO)
  SESSION_SECRET      ключ подписи cookie сессии (если не задан, генерируется при старте)
  SESSION_HOURS       срок жизни сессии, по умолчанию 12
  KB_PATH             путь к kb.json (по умолчанию data/kb.json рядом с app/)
  CHAT_RATE_PER_HOUR  лимит запросов к ассистенту с одного IP (по умолчанию 60)
"""
import json
import logging
import os
import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cache import AnswerCache
from .prompt import PROMPT_VERSION, build_system_prompt

log = logging.getLogger("verba")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
KB_PATH = Path(os.getenv("KB_PATH", ROOT.parent / "data" / "kb.json"))

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "jun-qwen-3.8")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://agents.ai.atechlab.ru/v1").rstrip("/")
OPENAI_REASONING = os.getenv("OPENAI_REASONING", "").strip()
SYSTEM_ROLE = os.getenv("OPENAI_SYSTEM_ROLE", "system")
MAX_TOKENS = int(os.getenv("OPENAI_MAX_TOKENS", "4000"))
USERS = dict((u.split(":", 1)[0].strip().lower(), u.split(":", 1)[1]) for u in os.getenv("ACCESS_USERS", "").split(",") if ":" in u)
SESSION_SECRET = (os.getenv("SESSION_SECRET") or secrets.token_hex(32)).encode()
SESSION_HOURS = float(os.getenv("SESSION_HOURS", "12"))
COOKIE = "verba_session"
RATE = int(os.getenv("CHAT_RATE_PER_HOUR", "60"))

KB = json.loads(KB_PATH.read_text(encoding="utf-8"))
SYSTEM_PROMPT = build_system_prompt(KB["products"])
CACHE = AnswerCache(os.getenv("CACHE_PATH", "/data/cache.sqlite"), float(os.getenv("CACHE_TTL_DAYS", "30")))
CACHE_SCOPE = f"{OPENAI_MODEL}|{KB.get('generated_at')}|{PROMPT_VERSION}"
log.info("kb: %d позиций, системный промпт %d символов", len(KB["products"]), len(SYSTEM_PROMPT))

app = FastAPI(title="VERBA для врачей", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# ---- Авторизация: форма входа + подписанная cookie. Учётки пока из ACCESS_USERS. ----

def _sign(payload: str) -> str:
    return hmac.new(SESSION_SECRET, payload.encode(), hashlib.sha256).hexdigest()


def make_session(user: str) -> str:
    payload = base64.urlsafe_b64encode(f"{user}|{int(time.time() + SESSION_HOURS * 3600)}".encode()).decode()
    return f"{payload}.{_sign(payload)}"


def session_user(request: Request) -> str | None:
    raw = request.cookies.get(COOKIE, "")
    payload, _, sig = raw.partition(".")
    if not payload or not hmac.compare_digest(sig, _sign(payload)):
        return None
    try:
        user, exp = base64.urlsafe_b64decode(payload).decode().rsplit("|", 1)
    except Exception:
        return None
    if int(exp) < time.time() or user not in USERS:
        return None
    return user


def check_password(user: str, password: str) -> bool:
    expected = USERS.get(user)
    # сравниваем всегда, чтобы время ответа не выдавало существование логина
    return secrets.compare_digest(password.encode(), (expected or secrets.token_hex(8)).encode()) and expected is not None


class NeedLogin(Exception):
    def __init__(self, next_url: str):
        self.next_url = next_url


@app.exception_handler(NeedLogin)
async def need_login(request: Request, exc: NeedLogin):
    return RedirectResponse(f"/login?next={exc.next_url}", status_code=303)


def require_page(request: Request):
    if USERS and not session_user(request):
        raise NeedLogin(request.url.path)


def require_api(request: Request):
    if USERS and not session_user(request):
        raise HTTPException(401, "Сессия истекла, войдите снова")


def _safe_next(n: str) -> str:
    return n if n.startswith("/") and not n.startswith("//") else "/formulary"


@app.get("/login")
def login_page(request: Request, next: str = "/formulary"):
    if not USERS or session_user(request):
        return RedirectResponse(_safe_next(next), status_code=303)
    return FileResponse(STATIC / "login.html")


_login_hits: dict[str, deque] = defaultdict(deque)


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), next: str = Form("/formulary")):
    ip = client_ip(request)
    q, now = _login_hits[ip], time.time()
    while q and now - q[0] > 600:
        q.popleft()
    if len(q) >= 10:
        return RedirectResponse(f"/login?error=locked&next={_safe_next(next)}", status_code=303)
    if not check_password(username.strip().lower(), password):
        q.append(now)
        return RedirectResponse(f"/login?error=1&next={_safe_next(next)}", status_code=303)
    resp = RedirectResponse(_safe_next(next), status_code=303)
    resp.set_cookie(COOKIE, make_session(username.strip().lower()), max_age=int(SESSION_HOURS * 3600), httponly=True,
                    samesite="lax", secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/api/me")
def me(request: Request):
    return {"user": session_user(request), "auth_required": bool(USERS)}


def client_ip(request: Request) -> str:
    return request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'"
    return resp


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/formulary", dependencies=[Depends(require_page)])
def formulary():
    return FileResponse(STATIC / "formulary.html")


@app.get("/assistant", dependencies=[Depends(require_page)])
def assistant():
    return FileResponse(STATIC / "assistant.html")


IMAGES = KB_PATH.parent / "images"


@app.get("/images/{name}", dependencies=[Depends(require_api)])
def product_image(name: str):
    path = (IMAGES / name).resolve()
    if path.parent != IMAGES.resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/products", dependencies=[Depends(require_api)])
def products():
    return JSONResponse(KB, headers={"Cache-Control": "no-store"})


@app.get("/api/status", dependencies=[Depends(require_api)])
def status():
    return {"assistant_enabled": bool(OPENAI_API_KEY), "model": OPENAI_MODEL, "products": len(KB["products"]),
            "cache": CACHE.enabled,
            "kb_generated_at": KB.get("generated_at")}


class Msg(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=12000)


class ChatIn(BaseModel):
    messages: list[Msg] = Field(min_length=1, max_length=24)
    refresh: bool = False  # True = игнорировать кэш и пересчитать


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request):
    now, q = time.time(), _hits[client_ip(request)]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE:
        raise HTTPException(429, "Слишком много запросов, попробуйте позже")
    q.append(now)


@app.post("/api/chat", dependencies=[Depends(require_api), Depends(rate_limit)])
async def chat(body: ChatIn):
    if not OPENAI_API_KEY:
        raise HTTPException(503, "Ассистент не подключён: не задан ключ API")
    if body.messages[-1].role != "user":
        raise HTTPException(400, "Последнее сообщение должно быть от врача")

    msgs = [m.model_dump() for m in body.messages]
    key = CACHE.key(CACHE_SCOPE, msgs)
    if not body.refresh:
        hit = CACHE.get(key)
        if hit is not None:
            return StreamingResponse(iter([hit]), media_type="text/plain; charset=utf-8",
                                     headers={"Cache-Control": "no-store", "X-Answer-Cache": "hit"})

    payload = {
        "model": OPENAI_MODEL,
        "stream": True,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": SYSTEM_ROLE, "content": SYSTEM_PROMPT}] + msgs,
    }
    if OPENAI_REASONING:
        payload["reasoning_effort"] = OPENAI_REASONING
    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}

    client = httpx.AsyncClient(timeout=httpx.Timeout(240, connect=15))
    req = client.build_request("POST", f"{OPENAI_BASE_URL}/chat/completions", json=payload, headers=headers)
    try:
        upstream = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        await client.aclose()
        log.warning("llm connect error: %s", type(e).__name__)
        raise HTTPException(502, "Модель недоступна, попробуйте позже")
    if upstream.status_code != 200:
        text = (await upstream.aread()).decode("utf-8", "replace")[:500]
        await upstream.aclose()
        await client.aclose()
        # Текст переписки не логируем: там могут быть медицинские данные.
        log.warning("llm %s: %s", upstream.status_code, text)
        raise HTTPException(502, f"Модель вернула ошибку {upstream.status_code}")

    async def gen():
        usage, parts, finished = None, [], False
        try:
            async for line in upstream.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    finished = True
                    break
                try:
                    ev = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if ev.get("usage"):
                    usage = ev["usage"]
                for ch in ev.get("choices") or []:
                    delta = (ch.get("delta") or {}).get("content")
                    if delta:
                        parts.append(delta)
                        yield delta
                    if ch.get("finish_reason") in ("stop", "length"):
                        finished = True
        finally:
            await upstream.aclose()
            await client.aclose()
            if usage:
                log.info("chat usage: %s", usage)
            answer = "".join(parts)
            if finished and answer.strip():
                CACHE.put(key, answer)

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "X-Answer-Cache": "miss"})
