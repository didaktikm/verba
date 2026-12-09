"""Продажи БАД и мотивация врачей-терапевтов.

Хранение — тот же SQLite, что и история (DB_PATH). Пока реальных продаж нет,
при пустой базе создаются демо-данные (demo=1): их можно удалить или
пересоздать из раздела администратора. Таблица clients и поля client_id,
diagnosis, symptoms в продажах — задел под учёт пациентов: сейчас пустые.
"""
from __future__ import annotations

import calendar
import json
import random
import re
import sqlite3
import threading
import time
from datetime import date
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS therapists (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  photo TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  login TEXT,
  fictional INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS clients (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  therapist_id INTEGER,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  demo INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS bad_sales (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  therapist_id INTEGER NOT NULL,
  sold_at TEXT NOT NULL,
  sku TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  qty INTEGER NOT NULL DEFAULT 1,
  price INTEGER NOT NULL DEFAULT 0,
  amount INTEGER NOT NULL DEFAULT 0,
  client_id INTEGER,
  diagnosis TEXT,
  symptoms TEXT,
  demo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS bad_sales_t ON bad_sales(therapist_id, sold_at);
CREATE TABLE IF NOT EXISTS activity (
  therapist_id INTEGER NOT NULL,
  month TEXT NOT NULL,
  long_primary INTEGER NOT NULL DEFAULT 0,
  long_final INTEGER NOT NULL DEFAULT 0,
  checkup_primary INTEGER NOT NULL DEFAULT 0,
  checkup_final INTEGER NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0,
  lab_sum INTEGER NOT NULL DEFAULT 0,
  services_sum INTEGER NOT NULL DEFAULT 0,
  duty_shifts INTEGER NOT NULL DEFAULT 0,
  endoscopy INTEGER NOT NULL DEFAULT 0,
  special_studies INTEGER NOT NULL DEFAULT 0,
  microbiota INTEGER NOT NULL DEFAULT 0,
  demo INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (therapist_id, month)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Ставки из «Системы оплаты и мотивации врача-терапевта». Примерные: правятся в интерфейсе администратора.
DEFAULT_RATES = {
    "guarantee": 150000,
    "long_primary": 1000,
    "long_final": 1500,
    "checkup_primary": 1000,
    "checkup_final": 4000,
    "call": 300,
    "lab_pct": 5.0,
    "services_pct": 2.5,
    "duty_shift": 4000,
    "endoscopy_threshold": 10,
    "endoscopy_bonus": 10000,
    "special_steps": [[5, 5000], [10, 10000], [15, 15000]],
    "microbiota_each": 4500,
    "bad_pct": 5.0,
    "bad_pct_plan": 10.0,
    "dept_plan": 500000,
}

# Вымышленные врачи: добавляются к врачам с verbamayr.ru, чтобы аналитика была нагляднее.
FICTIONAL = [
    {"slug": "demo-kovaleva", "name": "Ковалёва Анна Сергеевна", "title": "Врач-терапевт (демо)", "login": "verba"},
    {"slug": "demo-orlov", "name": "Орлов Дмитрий Павлович", "title": "Врач-терапевт (демо)"},
    {"slug": "demo-lebedeva", "name": "Лебедева Мария Игоревна", "title": "Врач-терапевт, диетолог (демо)"},
]

MONTHS_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]


def month_label(ym: str) -> str:
    y, m = ym.split("-")
    return f"{MONTHS_RU[int(m) - 1].capitalize()} {y}"


def shift_month(ym: str, delta: int) -> str:
    y, m = map(int, ym.split("-"))
    i = y * 12 + (m - 1) + delta
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def parse_price(s: str) -> int:
    digits = re.sub(r"[^\d]", "", (s or "").split("₽")[0])
    return int(digits) if digits else 0


def rub(v) -> str:
    return f"{int(round(v)):,}".replace(",", "\u00a0")


def pct(v) -> str:
    return f"{v:g}".replace(".", ",")


def step_bonus(count: int, steps: list) -> int:
    best = 0
    for need, pay in sorted(steps):
        if count >= need:
            best = pay
    return int(best)


def compute_income(act: dict, bad_sum: int, plan_met: bool, r: dict) -> dict:
    """Месячный доход по формуле документа. Возвращает строки расчёта и итог."""
    a = {k: int(act.get(k) or 0) for k in (
        "long_primary", "long_final", "checkup_primary", "checkup_final", "calls", "lab_sum",
        "services_sum", "duty_shifts", "endoscopy", "special_studies", "microbiota")}
    consult = (a["long_primary"] * r["long_primary"] + a["long_final"] * r["long_final"]
               + a["checkup_primary"] * r["checkup_primary"] + a["checkup_final"] * r["checkup_final"])
    over = max(0, consult - r["guarantee"])
    bad_rate = r["bad_pct_plan"] if plan_met else r["bad_pct"]
    rows = [
        ("guarantee", "Гарантированная оплата", f"не менее {rub(r['guarantee'])} ₽", r["guarantee"]),
        ("consult_over", "Превышение по консультациям",
         f"консультации на {rub(consult)} ₽: первичных {a['long_primary'] + a['checkup_primary']}, заключительных {a['long_final'] + a['checkup_final']}", over),
        ("calls", "Звонки пациентам", f"{a['calls']} × {rub(r['call'])} ₽", a["calls"] * r["call"]),
        ("lab", "Доп. лабораторные анализы", f"назначения на {rub(a['lab_sum'])} ₽ × {pct(r['lab_pct'])}%", round(a["lab_sum"] * r["lab_pct"] / 100)),
        ("services", "Доп. услуги и процедуры", f"назначения на {rub(a['services_sum'])} ₽ × {pct(r['services_pct'])}%", round(a["services_sum"] * r["services_pct"] / 100)),
        ("duty", "Дежурства", f"{a['duty_shifts']} × {rub(r['duty_shift'])} ₽", a["duty_shifts"] * r["duty_shift"]),
        ("endoscopy", "Эндоскопия", f"исследований: {a['endoscopy']}, бонус от {r['endoscopy_threshold']}",
         r["endoscopy_bonus"] if a["endoscopy"] >= r["endoscopy_threshold"] else 0),
        ("special", "Спец. исследования", f"генетика, орг. кислоты, микробиота: {a['special_studies']}, выплата по ступени",
         step_bonus(a["special_studies"], r["special_steps"])),
        ("microbiota", "Секвенирование микробиоты", f"{a['microbiota']} × {rub(r['microbiota_each'])} ₽", a["microbiota"] * r["microbiota_each"]),
        ("bad", "Личные продажи БАД", f"{rub(bad_sum)} ₽ × {pct(bad_rate)}%" + (" — план отделения выполнен" if plan_met else ""),
         round(bad_sum * bad_rate / 100)),
    ]
    out = [{"key": k, "label": lbl, "detail": d, "amount": int(v)} for k, lbl, d, v in rows]
    return {"rows": out, "total": sum(x["amount"] for x in out), "consult_sum": consult,
            "bad_bonus": out[-1]["amount"], "bad_rate": bad_rate}


class Sales:
    def __init__(self, path: str, products: list[dict], therapists_json: Path | None = None):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.priced = [p for p in products if parse_price(p.get("price", "")) > 0 and str(p.get("not_bad")) != "True"]
        with self._db() as db:
            db.executescript(SCHEMA)
        self.sync_therapists(therapists_json)

    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    # ---------- настройки ----------
    def rates(self) -> dict:
        with self._db() as db:
            row = db.execute("SELECT value FROM settings WHERE key='rates'").fetchone()
        r = dict(DEFAULT_RATES)
        if row:
            r.update(json.loads(row["value"]))
        return r

    def set_rates(self, new: dict) -> dict:
        r = self.rates()
        for k, v in new.items():
            if k not in DEFAULT_RATES:
                continue
            if k == "special_steps":
                r[k] = [[int(a), int(b)] for a, b in v]
            else:
                r[k] = float(v) if isinstance(DEFAULT_RATES[k], float) else int(v)
        with self.lock, self._db() as db:
            db.execute("INSERT INTO settings(key, value) VALUES('rates', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (json.dumps(r),))
        return r

    # ---------- врачи ----------
    def sync_therapists(self, therapists_json: Path | None):
        items = []
        if therapists_json and therapists_json.exists():
            for t in json.loads(therapists_json.read_text(encoding="utf-8")):
                items.append({**t, "fictional": 0})
        items += [{**t, "fictional": 1} for t in FICTIONAL]
        with self.lock, self._db() as db:
            for t in items:
                cur = db.execute("SELECT id, login FROM therapists WHERE slug=?", (t["slug"],)).fetchone()
                if cur:
                    db.execute("UPDATE therapists SET name=?, title=?, photo=?, source=?, fictional=? WHERE id=?",
                               (t["name"], t.get("title", ""), t.get("photo", ""), t.get("source", ""), t["fictional"], cur["id"]))
                else:
                    login = t.get("login")
                    if login and db.execute("SELECT 1 FROM therapists WHERE login=?", (login,)).fetchone():
                        login = None
                    db.execute("INSERT INTO therapists(slug, name, title, photo, source, login, fictional) VALUES(?,?,?,?,?,?,?)",
                               (t["slug"], t["name"], t.get("title", ""), t.get("photo", ""), t.get("source", ""), login, t["fictional"]))

    def therapists(self) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM therapists WHERE active=1 ORDER BY fictional, name")]

    def therapist(self, tid: int) -> dict | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM therapists WHERE id=? AND active=1", (tid,)).fetchone()
        return dict(r) if r else None

    def therapist_for_login(self, login: str) -> dict | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM therapists WHERE login=? AND active=1", (login,)).fetchone()
        return dict(r) if r else None

    def set_login(self, tid: int, login: str | None):
        login = (login or "").strip().lower() or None
        with self.lock, self._db() as db:
            if login:
                db.execute("UPDATE therapists SET login=NULL WHERE login=?", (login,))
            db.execute("UPDATE therapists SET login=? WHERE id=?", (login, tid))

    # ---------- демо-данные ----------
    def has_data(self) -> bool:
        with self._db() as db:
            return bool(db.execute("SELECT 1 FROM bad_sales LIMIT 1").fetchone())

    def demo_count(self) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM bad_sales WHERE demo=1").fetchone()[0]

    def wipe_demo(self):
        with self.lock, self._db() as db:
            db.execute("DELETE FROM bad_sales WHERE demo=1")
            db.execute("DELETE FROM activity WHERE demo=1")
            db.execute("DELETE FROM clients WHERE demo=1")

    def generate_demo(self, months: int = 13, today: date | None = None, seed: int | None = None):
        today = today or date.today()
        rnd = random.Random(seed if seed is not None else int(time.time()))
        end = f"{today.year:04d}-{today.month:02d}"
        ths = self.therapists()
        if not self.priced:
            return
        self.wipe_demo()
        sales, acts = [], []
        for t in ths:
            skill = rnd.uniform(0.6, 1.5)          # «сила» врача: одни продают больше, другие меньше
            favs = rnd.sample(self.priced, k=min(12, len(self.priced)))
            for i in range(months):
                ym = shift_month(end, -(months - 1) + i)
                y, m = map(int, ym.split("-"))
                last_day = calendar.monthrange(y, m)[1]
                if ym == end:
                    last_day = today.day
                    frac = today.day / calendar.monthrange(y, m)[1]
                else:
                    frac = 1.0
                season = 1.0 + 0.25 * (m in (1, 2, 3, 10, 11)) - 0.15 * (m in (7, 8))
                trend = 0.85 + 0.3 * i / max(1, months - 1)
                n = max(0, int(rnd.gauss(7, 2.5) * skill * season * trend * frac))
                for _ in range(n):
                    p = rnd.choice(favs) if rnd.random() < 0.7 else rnd.choice(self.priced)
                    price = parse_price(p["price"])
                    qty = rnd.choices([1, 2, 3], weights=[70, 22, 8])[0]
                    d = f"{ym}-{rnd.randint(1, last_day):02d}"
                    sales.append((t["id"], d, str(p.get("sku", "")), p.get("title") or p.get("name"), qty, price, qty * price))
                k = skill * season * trend * frac
                acts.append((t["id"], ym,
                             int(rnd.gauss(55, 10) * k), int(rnd.gauss(45, 9) * k),
                             int(rnd.gauss(14, 4) * k), int(rnd.gauss(12, 4) * k),
                             int(rnd.gauss(30, 8) * k), int(rnd.gauss(90000, 25000) * k) // 100 * 100,
                             int(rnd.gauss(70000, 20000) * k) // 100 * 100, max(0, int(rnd.gauss(2, 1) * frac)),
                             max(0, int(rnd.gauss(9, 3) * k)), max(0, int(rnd.gauss(8, 4) * k)), max(0, int(rnd.gauss(2, 1.2) * k))))
        acts = [a[:2] + tuple(max(0, v) for v in a[2:]) for a in acts]
        with self.lock, self._db() as db:
            db.executemany("INSERT INTO bad_sales(therapist_id, sold_at, sku, title, qty, price, amount, demo) VALUES(?,?,?,?,?,?,?,1)", sales)
            db.executemany("""INSERT OR REPLACE INTO activity(therapist_id, month, long_primary, long_final, checkup_primary, checkup_final,
                              calls, lab_sum, services_sum, duty_shifts, endoscopy, special_studies, microbiota, demo)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1)""", acts)

    # ---------- аналитика ----------
    def _bad_by_month(self, db, months: list[str]) -> dict:
        lo, hi = months[0] + "-01", months[-1] + "-31"
        out = {}
        for r in db.execute("""SELECT therapist_id, substr(sold_at,1,7) AS ym, SUM(amount) s, COUNT(*) c, SUM(qty) q
                               FROM bad_sales WHERE sold_at BETWEEN ? AND ? GROUP BY therapist_id, ym""", (lo, hi)):
            out[(r["therapist_id"], r["ym"])] = (int(r["s"] or 0), int(r["c"]), int(r["q"] or 0))
        return out

    def summary(self, end: str, n: int, only: int | None = None) -> dict:
        months = [shift_month(end, -(n - 1) + i) for i in range(n)]
        r = self.rates()
        ths = self.therapists()
        with self._db() as db:
            bad = self._bad_by_month(db, months)
            acts = {(a["therapist_id"], a["month"]): dict(a) for a in db.execute(
                "SELECT * FROM activity WHERE month BETWEEN ? AND ?", (months[0], months[-1]))}
            q = """SELECT sku, title, SUM(qty) q, SUM(amount) s FROM bad_sales WHERE sold_at BETWEEN ? AND ?"""
            args = [months[0] + "-01", months[-1] + "-31"]
            if only:
                q += " AND therapist_id=?"
                args.append(only)
            top = [dict(x) for x in db.execute(q + " GROUP BY sku, title ORDER BY s DESC LIMIT 10", args)]
        dept = {ym: sum(v[0] for (tid, m), v in bad.items() if m == ym) for ym in months}
        plan_met = {ym: dept[ym] >= r["dept_plan"] for ym in months}
        rows = []
        for t in ths:
            if only and t["id"] != only:
                continue
            series = []
            for ym in months:
                s, c, qn = bad.get((t["id"], ym), (0, 0, 0))
                inc = compute_income(acts.get((t["id"], ym), {}), s, plan_met[ym], r)
                has = (t["id"], ym) in acts or c > 0
                series.append({"month": ym, "bad_sum": s, "bad_count": c, "bad_qty": qn,
                               "bad_bonus": inc["bad_bonus"] if has else 0, "income": inc["total"] if has else 0})
            rows.append({
                "id": t["id"], "name": t["name"], "title": t["title"], "photo": t["photo"], "fictional": bool(t["fictional"]),
                "login": t["login"], "series": series,
                "bad_sum": sum(x["bad_sum"] for x in series), "bad_count": sum(x["bad_count"] for x in series),
                "bad_qty": sum(x["bad_qty"] for x in series),
                "bad_bonus": sum(x["bad_bonus"] for x in series), "income": sum(x["income"] for x in series),
            })
        series = [{"month": ym, "label": month_label(ym),
                   "bad_sum": sum(t["series"][i]["bad_sum"] for t in rows),
                   "bad_qty": sum(t["series"][i]["bad_qty"] for t in rows),
                   "bad_bonus": sum(t["series"][i]["bad_bonus"] for t in rows),
                   "income": sum(t["series"][i]["income"] for t in rows),
                   "dept_sum": dept[ym], "plan_met": plan_met[ym]} for i, ym in enumerate(months)]
        return {
            "months": months, "end": end, "period": n, "rates": r, "therapists": rows, "series": series,
            "totals": {k: sum(x[k] for x in series) for k in ("bad_sum", "bad_qty", "bad_bonus", "income")},
            "top_products": top, "demo": self.demo_count() > 0,
        }

    def month_detail(self, tid: int, ym: str) -> dict:
        r = self.rates()
        with self._db() as db:
            act = db.execute("SELECT * FROM activity WHERE therapist_id=? AND month=?", (tid, ym)).fetchone()
            dept = db.execute("SELECT COALESCE(SUM(amount),0) FROM bad_sales WHERE sold_at LIKE ?", (ym + "-%",)).fetchone()[0]
            sales = [dict(x) for x in db.execute(
                """SELECT s.id, s.sold_at, s.sku, s.title, s.qty, s.price, s.amount, s.diagnosis, s.symptoms,
                          c.first_name, c.last_name
                   FROM bad_sales s LEFT JOIN clients c ON c.id = s.client_id
                   WHERE s.therapist_id=? AND s.sold_at LIKE ? ORDER BY s.sold_at, s.id""", (tid, ym + "-%"))]
        bad_sum = sum(s["amount"] for s in sales)
        inc = compute_income(dict(act) if act else {}, bad_sum, dept >= r["dept_plan"], r)
        clients = {}
        for s in sales:
            if s["last_name"]:
                key = f"{s['last_name']} {s['first_name']}"
                c = clients.setdefault(key, {"name": key, "amount": 0, "items": 0, "diagnoses": set()})
                c["amount"] += s["amount"]
                c["items"] += s["qty"]
                if s["diagnosis"]:
                    c["diagnoses"].add(s["diagnosis"])
        for c in clients.values():
            c["diagnoses"] = sorted(c["diagnoses"])
        return {"month": ym, "label": month_label(ym), "income": inc, "activity": dict(act) if act else None,
                "sales": sales, "bad_sum": bad_sum, "dept_sum": int(dept), "dept_plan": r["dept_plan"],
                "clients": list(clients.values())}
