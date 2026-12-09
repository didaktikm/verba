"""Хранилище SQLite: история диалогов врачей и корректировки ассистента (с журналом).

История: один диалог = одна запись, сообщения лежат JSON-списком.
Корректировки: каждая правка — строка; включение/выключение пишется в журнал (кто, когда, что).
Активные корректировки добавляются в системный промпт ассистента.
"""
import json
import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger("verba.store")

SCHEMA = """
create table if not exists conversations (
  id text primary key,
  owner text not null,
  title text not null,
  messages text not null,
  model text,
  created real not null,
  updated real not null
);
create index if not exists conversations_owner on conversations(owner, updated desc);
create table if not exists directives (
  id integer primary key autoincrement,
  text text not null,
  context text,
  author text not null,
  created real not null,
  active integer not null default 1,
  conflict text
);
create table if not exists directive_log (
  id integer primary key autoincrement,
  directive_id integer not null,
  action text not null,
  actor text not null,
  at real not null,
  note text
);
"""


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        log.info("хранилище: %s", path)

    # ---------- история ----------
    def save_conversation(self, conv_id: str | None, owner: str, messages: list[dict], model: str) -> str:
        now = time.time()
        first = next((m["content"] for m in messages if m["role"] == "user"), "Без названия")
        title = " ".join(first.split())[:140]
        with self.lock:
            row = None
            if conv_id:
                row = self.db.execute("select owner from conversations where id = ?", (conv_id,)).fetchone()
            if row and row["owner"] == owner:
                self.db.execute("update conversations set messages = ?, model = ?, updated = ? where id = ?",
                                (json.dumps(messages, ensure_ascii=False), model, now, conv_id))
            else:
                if row or not conv_id:  # чужой id или его нет — новый диалог
                    conv_id = uuid.uuid4().hex[:16]
                self.db.execute("insert into conversations values (?, ?, ?, ?, ?, ?, ?)",
                                (conv_id, owner, title, json.dumps(messages, ensure_ascii=False), model, now, now))
            self.db.commit()
        return conv_id

    def list_conversations(self, owner: str, limit: int = 200) -> list[dict]:
        with self.lock:
            rows = self.db.execute("select id, title, updated, model, messages from conversations where owner = ? "
                                   "order by updated desc limit ?", (owner, limit)).fetchall()
        return [{"id": r["id"], "title": r["title"], "updated": r["updated"], "model": r["model"],
                 "turns": sum(1 for m in json.loads(r["messages"]) if m["role"] == "user")} for r in rows]

    def get_conversation(self, owner: str, conv_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("select * from conversations where id = ? and owner = ?", (conv_id, owner)).fetchone()
        if not r:
            return None
        return {"id": r["id"], "title": r["title"], "messages": json.loads(r["messages"]), "model": r["model"],
                "created": r["created"], "updated": r["updated"]}

    def delete_conversation(self, owner: str, conv_id: str) -> bool:
        with self.lock:
            cur = self.db.execute("delete from conversations where id = ? and owner = ?", (conv_id, owner))
            self.db.commit()
        return cur.rowcount > 0

    # ---------- корректировки ----------
    def add_directive(self, text: str, author: str, context: str = "", conflict: str = "", active: bool = True) -> int:
        now = time.time()
        with self.lock:
            cur = self.db.execute("insert into directives (text, context, author, created, active, conflict) values (?, ?, ?, ?, ?, ?)",
                                  (text, context, author, now, int(active), conflict or None))
            did = cur.lastrowid
            self.db.execute("insert into directive_log (directive_id, action, actor, at, note) values (?, ?, ?, ?, ?)",
                            (did, "add" if active else "add_pending", author, now, conflict or None))
            self.db.commit()
        return did

    def set_directive_active(self, did: int, active: bool, actor: str, note: str = "") -> bool:
        with self.lock:
            cur = self.db.execute("update directives set active = ? where id = ?", (int(active), did))
            if cur.rowcount:
                self.db.execute("insert into directive_log (directive_id, action, actor, at, note) values (?, ?, ?, ?, ?)",
                                (did, "enable" if active else "disable", actor, time.time(), note or None))
            self.db.commit()
        return cur.rowcount > 0

    def directives(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("select * from directives order by id desc").fetchall()
        return [dict(r) for r in rows]

    def active_directives(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("select id, text from directives where active = 1 order by id").fetchall()
        return [dict(r) for r in rows]

    def log(self, limit: int = 300) -> list[dict]:
        with self.lock:
            rows = self.db.execute("select l.*, d.text from directive_log l join directives d on d.id = l.directive_id "
                                   "order by l.id desc limit ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def rollback_to(self, ts: float, actor: str) -> int:
        """Вернуть набор активных корректировок к состоянию на момент ts (по журналу)."""
        with self.lock:
            rows = self.db.execute("select directive_id, action from directive_log where at <= ? order by id", (ts,)).fetchall()
            state: dict[int, bool] = {}
            for r in rows:
                state[r["directive_id"]] = r["action"] in ("add", "enable")
            changed = 0
            for d in self.db.execute("select id, active from directives").fetchall():
                want = state.get(d["id"], False)
                if bool(d["active"]) != want:
                    self.db.execute("update directives set active = ? where id = ?", (int(want), d["id"]))
                    self.db.execute("insert into directive_log (directive_id, action, actor, at, note) values (?, ?, ?, ?, ?)",
                                    (d["id"], "enable" if want else "disable", actor, time.time(),
                                     time.strftime("откат к состоянию на %d.%m.%Y %H:%M", time.localtime(ts))))
                    changed += 1
            self.db.commit()
        return changed
