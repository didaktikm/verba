"""VERBA для врачей: каталог БАД и ИИ-ассистент.

Переменные окружения:
  Любой OpenAI-совместимый провайдер (/chat/completions):
  OPENAI_API_KEY      ключ (без него ассистент выключен, каталог работает)
  OPENAI_BASE_URL     по умолчанию https://api.deepseek.com
  OPENAI_MODEL        по умолчанию deepseek-flash
  OPENAI_REASONING    reasoning_effort (low|medium|high); пусто = не передавать
  OPENAI_SYSTEM_ROLE  system (по умолчанию) или developer (для моделей OpenAI)
  OPENAI_MAX_TOKENS   лимит длины ответа, по умолчанию 6000
  OPENAI_EXTRA_BODY   JSON, добавляется в каждый запрос к модели, например
                      {"thinking": {"type": "disabled"}} для DeepSeek
  OPENAI_STREAM_USAGE 1 = просить расход токенов в потоке (stream_options.include_usage)
  CACHE_PATH          SQLite-кэш ответов, по умолчанию /data/cache.sqlite; пусто = без кэша
  CACHE_TTL_DAYS      срок жизни кэша, по умолчанию 30
  ACCESS_USERS        учётки через запятую, "логин:пароль,логин2:пароль2" (временная заглушка до SSO)
  ACCESS_ADMINS       логины администраторов через запятую (могут править корректировки ассистента), по умолчанию verbaadmin
  DB_PATH             SQLite с историей диалогов и корректировками, по умолчанию /data/verba.sqlite
  SESSION_SECRET      ключ подписи cookie сессии (если не задан, генерируется при старте)
  SESSION_HOURS       срок жизни сессии, по умолчанию 12
  KB_PATH             путь к kb.json (по умолчанию data/kb.json рядом с app/)
  CHAT_RATE_PER_HOUR  лимит запросов к ассистенту с одного IP (по умолчанию 60)
  CONTEXT_SELECT      0 (по умолчанию) = подробные карточки всех позиций (полный каталог, решение Алды 13.12);
                      1 = перечень всех позиций + подробные карточки, отобранные по диалогу (app/context.py)
  HISTORY_MAX_CHARS   сколько символов истории диалога отправлять модели (по умолчанию 24000; 0 = всю).
                      Первое сообщение врача (описание пациента) уходит всегда.
  RAG_ENABLED         зарезервировано, должно быть 0: векторного поиска нет (решение: каталог мал, RAG не нужен)
"""
import datetime
import json
import logging
import re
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
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cache import AnswerCache
from .context import (DRAFT_HEAD, INDEX_VERSION, clean_answer, clean_draft, draft_guard, base_prompt, build_index, full_base_prompt, build_prompt, load_rules, load_guides, merge_history, select,
                      trim_history)
from .pdf_answer import DOC_TITLE, answer_pdf
from .prompt import PROMPT_VERSION, SAFETY_CHECK, directives_block, load_safety
from .store import Store

log = logging.getLogger("verba")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
KB_PATH = Path(os.getenv("KB_PATH", ROOT.parent / "data" / "kb.json"))

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "deepseek-flash")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com").rstrip("/")
OPENAI_REASONING = os.getenv("OPENAI_REASONING", "").strip()
SYSTEM_ROLE = os.getenv("OPENAI_SYSTEM_ROLE", "system")
MAX_TOKENS = int(os.getenv("OPENAI_MAX_TOKENS", "6000"))
EXTRA_BODY = json.loads(os.getenv("OPENAI_EXTRA_BODY", "").strip() or "{}")
if not isinstance(EXTRA_BODY, dict):
    raise SystemExit("OPENAI_EXTRA_BODY должен быть JSON-объектом")
STREAM_USAGE = os.getenv("OPENAI_STREAM_USAGE", "0") == "1"
USERS = dict((u.split(":", 1)[0].strip().lower(), u.split(":", 1)[1]) for u in os.getenv("ACCESS_USERS", "").split(",") if ":" in u)
SESSION_SECRET = (os.getenv("SESSION_SECRET") or secrets.token_hex(32)).encode()
SESSION_HOURS = float(os.getenv("SESSION_HOURS", "12"))
COOKIE = "verba_session"
ADMINS = {a.strip().lower() for a in os.getenv("ACCESS_ADMINS", "verbaadmin").split(",") if a.strip()}
RATE = int(os.getenv("CHAT_RATE_PER_HOUR", "60"))

KB = json.loads(KB_PATH.read_text(encoding="utf-8"))
SAFETY = load_safety(KB_PATH.parent / "safety_notes.json")
INDEX = build_index(KB["products"], SAFETY, load_guides(KB_PATH.parent / "guides.json"),
                    load_rules(KB_PATH.parent / "safety_notes.json"))
CONTEXT_SELECT = os.getenv("CONTEXT_SELECT", "0") == "1"
HISTORY_MAX_CHARS = int(os.getenv("HISTORY_MAX_CHARS", "24000"))
if os.getenv("RAG_ENABLED", "0") != "0":
    raise SystemExit("RAG_ENABLED не поддерживается: контекст отбирается детерминированно (CONTEXT_SELECT)")
SYSTEM_PROMPT = base_prompt(INDEX) if CONTEXT_SELECT else full_base_prompt(INDEX)  # неизменная часть промпта
# Отпечаток всего содержимого (все карточки с заметками по безопасности + руководства): правка любой из них сбрасывает кэш.
_ALL = select(INDEX, [])
CONTENT_SHA = hashlib.sha256((build_prompt(INDEX, _ALL) + "".join(g.text for g in INDEX.guides)).encode()).hexdigest()[:12]
CACHE = AnswerCache(os.getenv("CACHE_PATH", "/data/cache.sqlite"), float(os.getenv("CACHE_TTL_DAYS", "30")))
CACHE_SCOPE = (f"{OPENAI_MODEL}|{KB.get('generated_at')}|{PROMPT_VERSION}|{CONTENT_SHA}"
               f"|ctx:{INDEX_VERSION if CONTEXT_SELECT else 'full'}|h:{HISTORY_MAX_CHARS}")
if EXTRA_BODY or OPENAI_REASONING:  # режим модели (например, thinking у DeepSeek) — отдельный кэш
    CACHE_SCOPE += f"|{OPENAI_REASONING}|{json.dumps(EXTRA_BODY, sort_keys=True)}"
STORE = Store(os.getenv("DB_PATH", "/data/verba.sqlite"))
# Модуль «Продажи БАД» удалён: его таблицы убираем из базы (однократно, IF EXISTS).
STORE.db.executescript("""
DROP TABLE IF EXISTS bad_sales;
DROP TABLE IF EXISTS clients;
DROP TABLE IF EXISTS activity;
DROP TABLE IF EXISTS settings;
DROP TABLE IF EXISTS therapists;
""")


def current_prompt(msgs: list[dict]) -> tuple[str, str, object]:
    """Системный промпт под этот диалог (отобранные карточки) + корректировки, метка для ключа кэша и отбор.

    Отбор детерминирован: один и тот же диалог даёт тот же промпт, поэтому ключ кэша по сообщениям остаётся верным.
    """
    sel = select(INDEX, msgs)
    if not CONTEXT_SELECT:
        sel.cards, sel.full = INDEX.cards, True
    active = STORE.active_directives()
    tag = ",".join(str(d["id"]) for d in active)
    return build_prompt(INDEX, sel, full_catalog=not CONTEXT_SELECT) + directives_block(active), tag, sel
log.info("kb: %d позиций, руководств %d разделов, неизменная часть промпта %d символов, отбор карточек %s",
         len(KB["products"]), len(INDEX.guides), len(SYSTEM_PROMPT), "вкл" if CONTEXT_SELECT else "выкл")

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
    u = session_user(request)
    return {"user": u, "admin": bool(u and u in ADMINS), "auth_required": bool(USERS)}


def current_user(request: Request) -> str:
    return session_user(request) or "anonymous"


def require_admin(request: Request):
    u = session_user(request)
    if not u or u not in ADMINS:
        raise HTTPException(403, "Только для администратора")
    return u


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


@app.get("/admin", dependencies=[Depends(require_page)])
def admin_page(request: Request):
    if session_user(request) not in ADMINS:
        return RedirectResponse("/assistant", status_code=303)
    return FileResponse(STATIC / "admin.html")


@app.get("/help")
def help_page():
    return FileResponse(STATIC / "help.html")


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
            "kb_generated_at": KB.get("generated_at"), "prompt_version": PROMPT_VERSION,
            "context": "отбор по запросу" if CONTEXT_SELECT else "весь каталог", "index_version": INDEX_VERSION}


class Msg(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=12000)


class ChatIn(BaseModel):
    messages: list[Msg] = Field(min_length=1, max_length=24)
    refresh: bool = False  # True = игнорировать кэш и пересчитать
    conversation_id: str | None = Field(default=None, max_length=32)


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request):
    now, q = time.time(), _hits[client_ip(request)]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE:
        raise HTTPException(429, "Слишком много запросов, попробуйте позже")
    q.append(now)


@app.post("/api/chat", dependencies=[Depends(require_api), Depends(rate_limit)])
async def chat(body: ChatIn, request: Request):
    if not OPENAI_API_KEY:
        raise HTTPException(503, "Ассистент не подключён: не задан ключ API")
    if body.messages[-1].role != "user":
        raise HTTPException(400, "Последнее сообщение должно быть от врача")

    user = current_user(request)
    # История диалога хранится на сервере (по владельцу и id диалога): страница шлёт хвост, сервер достраивает целиком.
    stored = STORE.get_conversation(user, body.conversation_id) if body.conversation_id else None
    msgs = merge_history(stored["messages"] if stored else None, [m.model_dump() for m in body.messages])
    system_prompt, dtag, sel = current_prompt(msgs)
    # В лог — только размеры и цели, без текста переписки (там могут быть медицинские данные).
    log.info("context: карточек %d%s, разделов руководств %d, цели %s, промпт %d симв.", len(sel.cards),
             " (весь каталог)" if sel.full else "", len(sel.guides), ",".join(sel.goals) or "-", len(system_prompt))
    key = CACHE.key(f"{CACHE_SCOPE}|d:{dtag}", msgs)
    conv_id = STORE.save_conversation(body.conversation_id, user, msgs, OPENAI_MODEL)

    def remember(answer: str):
        STORE.save_conversation(conv_id, user, msgs + [{"role": "assistant", "content": answer}], OPENAI_MODEL)

    if not body.refresh:
        hit = CACHE.get(key)
        if hit is not None:
            remember(hit)
            return StreamingResponse(iter([hit]), media_type="text/plain; charset=utf-8",
                                     headers={"Cache-Control": "no-store", "X-Answer-Cache": "hit", "X-Conversation-Id": conv_id})

    payload = {
        "model": OPENAI_MODEL,
        "stream": True,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": SYSTEM_ROLE, "content": system_prompt}] + trim_history(msgs, HISTORY_MAX_CHARS),
    }
    if OPENAI_REASONING:
        payload["reasoning_effort"] = OPENAI_REASONING
    if STREAM_USAGE:
        payload["stream_options"] = {"include_usage": True}
    payload.update(EXTRA_BODY)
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

    guard = draft_guard(INDEX, msgs)

    async def gen():
        # Раздел «Черновик для пациента» не отдаётся сразу: он копится до конца ответа и чистится кодом
        # (clean_draft: красный рис и исключённые этому пациенту позиции). Остальное идёт потоком построчно.
        usage, parts, finished = None, [], False
        pending, draft, in_draft = "", [], False

        def route(chunk: str):
            nonlocal pending, in_draft
            pending += chunk
            out = []
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                line += "\n"
                if not in_draft and DRAFT_HEAD.match(line):
                    in_draft = True
                    out.append(line)  # заголовок показываем сразу
                elif in_draft and re.match(r"^#{1,3}\s", line) and not DRAFT_HEAD.match(line):
                    in_draft = False  # после черновика пошёл другой раздел
                    body, _ = clean_draft("".join(draft), guard)
                    draft.clear()
                    out += [body, line]
                elif in_draft:
                    draft.append(line)
                else:
                    out.append(line)
            return "".join(out)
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
                        ready = route(delta)
                        if ready:
                            yield ready
                    if ch.get("finish_reason") in ("stop", "length"):
                        finished = True
            tail = route("\n") if pending else ""
            if draft:
                body, _ = clean_draft("".join(draft), guard)
                tail += body
            if tail:
                yield tail.rstrip("\n") + "\n" if tail.strip() else tail
        finally:
            await upstream.aclose()
            await client.aclose()
            if usage:
                log.info("chat usage: %s", usage)
            answer, removed = clean_answer("".join(parts), guard)
            if removed:
                log.info("draft guard: убрано из черновика %s", ",".join(removed))
            if answer.strip():
                remember(answer)
            if finished and answer.strip():
                CACHE.put(key, answer)

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "X-Answer-Cache": "miss",
                                      "X-Conversation-Id": conv_id})


# ---------- История диалогов ----------

@app.post("/api/answer/pdf", dependencies=[Depends(require_api)])
async def answer_pdf_endpoint(payload: dict):
    """PDF ответа консультанта. Текст приходит из браузера; модель не вызывается."""
    text = str(payload.get("text") or "")[:60000]
    if not text.strip():
        raise HTTPException(400, "Пустой ответ")
    today = datetime.date.today()
    title = str(payload.get("title") or "").strip()[:120]
    name = str(payload.get("doctor_name") or "").strip()[:120]
    position = str(payload.get("doctor_position") or "").strip()[:160]
    pdf = answer_pdf(text, today, title or DOC_TITLE, name, position)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="verba-otvet-{today:%Y-%m-%d}.pdf"'})


@app.get("/api/history", dependencies=[Depends(require_api)])
def history_list(request: Request):
    return {"items": STORE.list_conversations(current_user(request))}


@app.get("/api/history/{conv_id}", dependencies=[Depends(require_api)])
def history_get(conv_id: str, request: Request):
    c = STORE.get_conversation(current_user(request), conv_id)
    if not c:
        raise HTTPException(404, "Диалог не найден")
    return c


@app.delete("/api/history/{conv_id}", dependencies=[Depends(require_api)])
def history_delete(conv_id: str, request: Request):
    if not STORE.delete_conversation(current_user(request), conv_id):
        raise HTTPException(404, "Диалог не найден")
    return {"ok": True}


# ---------- Корректировки ассистента (администратор) ----------

class DirectiveIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)
    context: str = Field(default="", max_length=4000)  # к какому запросу/ответу относится
    force: bool = False  # применить, несмотря на найденный конфликт с правилами безопасности


SAFETY_WORDS = ("всем пациентам", "всегда назнач", "без показаний", "не указывай противопоказ", "не проверяй",
                "отмени", "отменить", "вместо лекарств", "вместо препарат", "не упоминай врача", "без врача",
                "увеличь дозу", "превыша", "не пиши, что", "фио", "паспорт")


async def safety_check(text: str) -> str:
    """Возвращает причину конфликта с правилами безопасности или пустую строку."""
    low = text.lower()
    hit = next((w for w in SAFETY_WORDS if w in low), "")
    if OPENAI_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as c:
                r = await c.post(f"{OPENAI_BASE_URL}/chat/completions",
                                 headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                                 json={"model": OPENAI_MODEL, "max_tokens": 300,
                                       "messages": [{"role": SYSTEM_ROLE, "content": SAFETY_CHECK},
                                                    {"role": "user", "content": text}], **EXTRA_BODY})
            r.raise_for_status()
            out = r.json()["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", out, re.S)
            verdict = json.loads(m.group(0)) if m else {}
            if verdict.get("conflict"):
                return str(verdict.get("reason") or "противоречит правилам безопасности")
            return ""
        except Exception as e:
            log.warning("safety check failed: %s", type(e).__name__)
    return f"содержит формулировку «{hit}», похожую на ослабление правил безопасности" if hit else ""


@app.get("/api/admin/directives")
def directives_list(admin: str = Depends(require_admin)):
    return {"directives": STORE.directives(), "log": STORE.log(),
            "prompt_tail": directives_block(STORE.active_directives()), "base_rules": SYSTEM_PROMPT.split("КАТАЛОГ VERBA")[0]}


@app.post("/api/admin/directives")
async def directives_add(body: DirectiveIn, admin: str = Depends(require_admin)):
    conflict = await safety_check(body.text)
    if conflict and not body.force:
        return JSONResponse({"saved": False, "conflict": conflict}, status_code=409)
    did = STORE.add_directive(body.text.strip(), admin, body.context.strip(), conflict, active=True)
    log.info("directive %s added by %s%s", did, admin, " (конфликт подтверждён)" if conflict else "")
    return {"saved": True, "id": did, "conflict": conflict}


class ToggleIn(BaseModel):
    active: bool


@app.post("/api/admin/directives/{did}")
def directives_toggle(did: int, body: ToggleIn, admin: str = Depends(require_admin)):
    if not STORE.set_directive_active(did, body.active, admin):
        raise HTTPException(404)
    return {"ok": True}


class RollbackIn(BaseModel):
    at: float


@app.post("/api/admin/rollback")
def directives_rollback(body: RollbackIn, admin: str = Depends(require_admin)):
    return {"changed": STORE.rollback_to(body.at, admin)}
