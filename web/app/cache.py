"""Кэш ответов ассистента (SQLite).

Ключ = модель + версия формуляра + версия правил + нормализованный диалог.
Одинаковый запрос врача отдаётся из кэша мгновенно, без повторного прохода модели по формуляру.
Смена формуляра (kb.json), модели или правил автоматически даёт новые ключи.
"""
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger("verba.cache")


def normalize(text: str) -> str:
    t = text.lower().replace("ё", "е")
    t = re.sub(r"\s+", " ", t)
    return t.strip(" .,!?;:")


class AnswerCache:
    def __init__(self, path: str, ttl_days: float):
        self.ttl = ttl_days * 86400
        self.db = None
        self.lock = threading.Lock()
        if not path:
            return
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path, check_same_thread=False)
            self.db.execute("create table if not exists answers (key text primary key, answer text, created real, hits integer default 0)")
            self.db.execute("delete from answers where created < ?", (time.time() - self.ttl,))
            self.db.commit()
            log.info("кэш ответов: %s", path)
        except Exception as e:  # кэш не обязателен для работы
            log.warning("кэш выключен: %s", e)
            self.db = None

    @property
    def enabled(self) -> bool:
        return self.db is not None

    @staticmethod
    def key(scope: str, messages: list[dict]) -> str:
        norm = [(m["role"], normalize(m["content"])) for m in messages]
        return hashlib.sha256(json.dumps([scope, norm], ensure_ascii=False).encode()).hexdigest()

    def get(self, key: str) -> str | None:
        if not self.db:
            return None
        with self.lock:
            row = self.db.execute("select answer, created from answers where key = ?", (key,)).fetchone()
            if not row or row[1] < time.time() - self.ttl:
                return None
            self.db.execute("update answers set hits = hits + 1 where key = ?", (key,))
            self.db.commit()
            return row[0]

    def put(self, key: str, answer: str) -> None:
        if not self.db:
            return
        with self.lock:
            self.db.execute("insert or replace into answers (key, answer, created) values (?, ?, ?)", (key, answer, time.time()))
            self.db.commit()
