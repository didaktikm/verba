"""Отбор контекста по БАД для запроса врача: чанки, детерминированный индекс, история.

Без векторной базы и без RAG-агента. Всё считается правилами и словарями, поэтому
один и тот же диалог всегда даёт один и тот же контекст (это важно для кэша ответов
и для воспроизводимости проверок).

Чанки:
  * карточка БАД = один чанк (поля карточки + заметки по безопасности по артикулу);
  * руководства из guides.json режутся по заголовкам ## / ###, таблица стандартизации — по строкам (цель = строка).

Индекс (build_index): артикул -> чанк, бренд -> чанки, цель -> чанки, раздел руководства -> чанк.

Контекст запроса (select):
  1. весь диалог: все сообщения врача + артикулы из прошлых ответов ассистента (история диалога);
  2. артикулы и названия позиций, упомянутые в тексте -> их карточки;
  3. бренд, упомянутый в тексте -> все карточки бренда;
  4. цели (сон, ЖКТ, вес, суставы, ...) по словарю GOALS -> карточки этих целей и разделы руководств;
  5. если ничего не нашлось или запрос про весь ассортимент -> весь каталог, как раньше.

Заметки по безопасности (safety_notes.json) не ищутся: они приклеены к карточке по артикулу в коде,
поэтому попадают в контекст вместе с любой отобранной карточкой.

Системный промпт = правила + краткий перечень ВСЕХ позиций (строка на позицию, неизменная часть,
кэшируется у провайдера) + подробные карточки отобранных позиций + разделы руководств.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .prompt import CONTEXT_RULE, CONTEXT_RULE_FULL, FINAL_CHECK, SYSTEM_RULES, product_block

# Меняйте при правке словарей и правил отбора: входит в ключ кэша ответов.
INDEX_VERSION = "2026-12-13.3"


def norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    # кириллические «в12», «д3», «к2», «с» в названиях витаминов -> латиница, как в карточках
    s = re.sub(r"(?<![а-яa-z])в(?=\s?(?:12|6|1|2|-?50)\b)", "b", s)
    s = re.sub(r"(?<![а-яa-z])д(?=\s?3\b)", "d", s)
    s = re.sub(r"(?<![а-яa-z])к(?=\s?2\b)", "k", s)
    s = re.sub(r"(?<![а-яa-z])q\s?10|(?<![а-яa-z])ку\s?10|коэнзим|убихинол", " q10 ", s)
    s = re.sub(r"\b([bdk])\s(\d)", r"\1\2", s)
    return s


# Цели: (ключ, название, что ищем в тексте врача, что ищем в карточке).
# Карточка относится к цели по названию (главное действующее вещество) и полю «Цели заезда» (стандарт VERBA).
# Состав и показания не смотрим: там длинные списки, и почти каждая позиция попала бы во все цели.
GOALS: list[tuple[str, str, str, str]] = [
    ("sleep", "Сон",
     r"\bсон\b|\bсна\b|\bсну\b|бессонниц|инсомни|засып|пробужден|просыпа|плохо спит|нарушени[ея] сна|мелатонин",
     r"качества сна|\bсон\b|\bсна\b|засып|магни|magnesium|глицин|теанин|5-htp|гамк|gaba|аминомасл|мелис|инозитол"),
    ("stress", "Стресс и ментальное здоровье",
     r"стресс|тревог|тревожн|депресс|выгоран|ментальн|раздражит|эмоцион|астени|паническ|нервн|психоэмоц|"
     r"сертралин|эсциталопрам|флуоксетин|пароксетин|венлафаксин|дулоксетин|амитриптилин|антидепресс|сиозс|снизс",
     r"стресс|тревож|магни|magnesium|глицин|теанин|5-htp|гамк|gaba|аминомасл|родиол|тирозин|инозитол|b-50|b-complex|b-комплекс|аминокисл"),
    ("gut", "Пищеварение и детокс",
     r"жкт|пищевар|кишечн|запор|диаре|стул|вздут|метеориз|срк|гастрит|гэрб|изжог|дисбиоз|микробиом|сибр|"
     r"антибиотик|панкреат|ферментн|желч|жкб|холецист|печен|нажбп|мажбп|стеатоз|гепат|детокс|дивертикул|"
     r"язв|хеликобакт|h\.?\s?pylori|ипп|омепразол|эзомепразол|пантопразол|рабепразол",
     r"пищевар|кишечн|микробиом|пробиот|метабиот|бифидо|лакто|фермент|клетчат|волокн|пребиот|артишок|папай|глютамин|"
     r"куркум|печен|желч|дайго|daigo|om-x|клинокол|колонбаланс|конфицим|долоцим|оптифайбер|optifibre|детокс"),
    ("weight", "Снижение веса и метаболизм",
     r"вес[ау]?\b|похуд|ожирен|избыточн|талии|инсулинорез|homa|сахарн|\bсд\b|сд ?2|диабет|глюкоз|hba1c|гликир|"
     r"преддиабет|метаболическ|метформин|инсулин|гипергликем",
     r"снижение веса|метабол|хром|омега|альфа-липо|диафит|age breaker|эйдж брейкер|глюкоз|инсулин|углевод"),
    ("cardio", "Сердце, сосуды, липиды",
     r"лпнп|холестер|дислипид|липид|триглицер|атероскл|ибс|инфаркт|инсульт|\bаг\b|гипертон|давлени|сердц|кардио|"
     r"аритми|фибрилляц|\bфп\b|статин|аторвастатин|розувастатин|варфарин|антикоагул|апиксабан|ривароксабан|"
     r"дабигатран|клопидогрел|аспирин|ацетилсалицил",
     r"омега|липид|армолипид|q10|таурин|сердеч|сосуд|холестер|ресвератрол|магни"),
    ("energy", "Энергия, усталость, дефициты",
     r"устал|утомл|энерги|слабост|астени|сонлив|анеми|ферритин|желез|гемоглоб|\bb12\b|фолат|фолиев|"
     r"витамин[а-я]* d|\bd3?\b|25\(oh\)|дефицит|веган|вегетар",
     r"энерги|желез|b12|b-50|b-complex|b-комплекс|фолат|метафолин|метилфолат|q10|витамин d|d3|тирозин|аминокисл|бонап|bone-up"),
    ("joints", "Суставы, кости, боль (ОДА)",
     r"сустав|артроз|остеоартр|артрит|подагр|\bода\b|позвоночн|спин[аеуы]|поясниц|остеохондр|болевой|боль в (?:спин|колен|шее|поясниц|сустав)|"
     r"остеопор|остеопен|"
     r"денситометр|перелом|кост[ьи]|связк|сухожил|мышц",
     r"\bода\b|сустав|хрящ|коллаген|глюкозамин|хондроит|босвелл|артро|msm|мсм|метилсульфонил|кальци|остео|бонап|bone-up|"
     r"\bk2\b|витамин k2|d3|омега"),
    ("antiox", "Антиоксиданты, долголетие, чек-ап",
     r"антиоксид|долголет|anti-?age|старен|чек-?ап|оксидат|курени|курит",
     r"антиоксид|глутатион|астаксант|q10|ресвератрол|селен|альфа-липо|куркум|витамин c|витамин е|витамин e|эстер-с|гранат"),
    ("skin", "Кожа, волосы, косметология",
     r"кож[аиеу]|волос|ногт|косметол|морщин|акне|угр|дерматит|псориаз|verbaskin|выпадени",
     r"кож|волос|ногт|косметол|коллаген|гиалурон|астаксант|цинк|биотин"),
    ("women", "Женское здоровье",
     r"менопауз|климакт|перименопауз|прилив|\bцикл|пмс|предменструал|женск|гинеколог|мастопат|спкя|поликистоз|"
     r"беремен|лактац|кормит|грудн[оы]м вскармл|зачат|эко\b|фертильн|контрацепт|гзт|мзгт|эндометриоз|миома",
     r"женск|примул|агнубаланс|нутрифем|фолат|метафолин|метилфолат|изофлавон|инозитол|гранат|желез"),
    ("men", "Мужское здоровье",
     r"простат|дгпж|аденом|эректил|потенц|тестостерон|мужск|андроген|пса\b|фертильн|сперм",
     r"мужск|сереноа|простат|цинк|аргинин"),
    ("immune", "Иммунитет",
     r"иммун|орви|простуд|инфекц|герпес|частые болезни|грипп",
     r"иммун|витамин c|эстер-с|цинк|d3|селен"),
    ("thyroid", "Щитовидная железа",
     r"щитовидн|\bаит\b|тиреоид|хашимото|гипотиреоз|гипертиреоз|тиреотокс|узлов|эутирокс|левотироксин|л-тироксин|ттг",
     r"селен|йод|тирозин|цинк|желез"),
]
GOAL_TITLES = {k: t for k, t, _, _ in GOALS}
_GOAL_Q = [(k, re.compile(q)) for k, _, q, _ in GOALS]
_GOAL_P = [(k, re.compile(p)) for k, _, _, p in GOALS]

# Запросы про весь ассортимент: отдаём весь каталог.
WHOLE_CATALOG = re.compile(r"весь (?:каталог|ассортимент|список)|все позиции|всё, что есть|все бад|полный (?:список|перечень|каталог)|"
                           r"какие бад есть|что есть в (?:каталоге|ассортименте)")
# Руководство про порядок оформления листа назначения подставляем только по прямому вопросу.
PROCESS_Q = re.compile(r"лист назначени|алгоритм назначени|оформ|бэк-офис|менеджер")

BRAND_ALIASES = {
    "VERBAVITA": r"verbavita|верба ?вита|вербавита",
    "NOW Foods": r"\bnow\b|нау ?фудс",
    "Biogena": r"biogena|биоген",
    "Jarrow Formulas": r"jarrow|джарроу",
    "Solgar": r"solgar|солгар",
    "NFO": r"\bnfo\b",
    "KWC": r"\bkwc\b",
    "Fine Japan": r"fine japan|файн джапан",
    "Dr. OHHIRA": r"ohhira|охира",
    "Liposomal Vitamins (LV)": r"liposomal vitamins|липосомал вит",
    "L'VIT": r"l'?vit\b",
    "Daigo": r"daigo|дайго|tamotsu|тамоцу",
}

# Слова названий, по которым позицию не узнать (общие для многих позиций).
GENERIC = set("""витамин витамины формула комплекс complex капсулы капс таблетки табл плюс липосомальный липосомальная
липосомальное мг мкг ме шт кап порошок саше стиков стик мл флакон флаконов голд gold форте forte жевательных пастилки
для с и в на по экстракт растительный двойная концентрация день капли таблетках жидкость гел мягкие""".split())


@dataclass
class Chunk:
    id: str
    kind: str              # card | guide
    title: str
    text: str
    sku: str = ""
    brand: str = ""
    goals: tuple[str, ...] = ()
    section: str = ""


@dataclass
class Index:
    cards: list[Chunk]                     # в порядке каталога
    guides: list[Chunk]
    by_sku: dict[str, Chunk] = field(default_factory=dict)
    by_brand: dict[str, list[Chunk]] = field(default_factory=dict)
    by_goal: dict[str, list[Chunk]] = field(default_factory=dict)
    names: list[tuple[Chunk, list[str]]] = field(default_factory=list)  # чанк -> основы слов названия
    catalog_list: str = ""                 # краткий перечень всех позиций
    rules: "SafetyRules" = None  # пункты с условиями и исключения из safety_notes.json

    def stats(self) -> dict:
        return {"cards": len(self.cards), "guides": len(self.guides), "brands": len(self.by_brand),
                "goals": {k: sum(1 for c in v if c.kind == "card") for k, v in self.by_goal.items()}}


def _stem(w: str) -> str:
    return w if len(w) <= 4 or any(ch.isdigit() for ch in w) else w[:max(4, len(w) - 2)]


def _name_stems(p: dict) -> list[str]:
    title = norm(p.get("title", ""))
    title = re.sub(r"№\s?\d+|\d+\s?(?:мг|мкг|ме|мл|г|капс\.?|табл\.?)\b|\d+\s?×\s?\d+", " ", title)
    words = re.findall(r"[a-zа-я0-9][a-zа-я0-9\-]*", title)
    brand_words = set(re.findall(r"[a-zа-я]+", norm(p.get("brand", ""))))
    out = []
    for w in words:
        w = w.strip("-")
        if w in GENERIC or w in brand_words or len(w) < 3 and not re.match(r"^[bdkq]\d", w):
            continue
        if w.isdigit():
            continue
        out.append(_stem(w))
    return out


def parse_guides(data: dict | None) -> list[Chunk]:
    """Руководства -> чанки по заголовкам; таблица стандартизации -> строка на цель."""
    chunks: list[Chunk] = []
    for f in (data or {}).get("files", []):
        name, text = f["name"], f["text"]
        if name == "po-celyam.md":
            continue  # указатель собран из поля «Цели заезда» карточек: дублирует карточки
        doc_title = (re.search(r"^# (.+)$", text, re.M) or [None, name])[1].strip()
        if name == "standartizaciya-po-celyam.md":
            lines = text.splitlines()
            head = [ln for ln in lines if ln.startswith("|")][:2]
            note = ("Документ 2023 года: часть названных продуктов отсутствует в текущем каталоге. "
                    "Рекомендовать только позиции из каталога ниже.")
            for ln in lines:
                if not ln.startswith("|") or ln in head:
                    continue
                goal_name = ln.strip("|").split("|")[0].strip()
                goals = tuple(k for k, rx in _GOAL_Q if rx.search(norm(goal_name)))
                chunks.append(Chunk(id=f"{name}#{goal_name}", kind="guide", title=doc_title, section=goal_name,
                                    goals=goals, text=f"{note}\n" + "\n".join(head + [ln])))
            continue
        parts = re.split(r"^(#{2,3} .+)$", text, flags=re.M)
        intro = parts[0].split("\n", 1)[1].strip() if "\n" in parts[0] else ""
        sections = [("Вступление", intro)] if intro else []
        sections += [(parts[i].lstrip("#").strip(), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
        for sec, body in sections:
            if not body:
                continue
            if name.startswith("algoritm"):
                goals = ("process",)
            else:
                goals = tuple(k for k, rx in _GOAL_P if rx.search(norm(doc_title + " " + sec + " " + body)))
                if name.startswith("probiotiki"):
                    goals = ("gut",)
            chunks.append(Chunk(id=f"{name}#{sec}", kind="guide", title=doc_title, section=sec, goals=goals, text=body))
    return chunks


def catalog_line(p: dict) -> str:
    sku = p.get("sku") or "без артикула"
    form = re.split(r"[;(]", p.get("form") or "")[0].strip()
    goals = "; ".join(re.sub(r"\s*\(.*$", "", g).strip() for g in (p.get("goals") or "").split(";") if g.strip())
    line = f"- {sku} · {p.get('title', '')}"
    if form:
        line += f" · {form}"
    if goals:
        line += f" · цели: {goals}"
    return line


@dataclass
class SafetyRules:
    """Пункты по безопасности с условиями и правила исключения из data/safety_notes.json."""
    conditions: dict[str, tuple[str, re.Pattern]] = field(default_factory=dict)  # ключ -> (название, regex)
    clauses: list[tuple[str, tuple, tuple, str]] = field(default_factory=list)   # (группа, артикулы, when, текст)
    exclusions: list[tuple[tuple, tuple, str, str]] = field(default_factory=list)  # (when, артикулы, группа, причина)


def load_rules(path) -> SafetyRules:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return SafetyRules()
    rules = SafetyRules(conditions={k: (v["title"], re.compile(v["regex"])) for k, v in data.get("conditions", {}).items()})
    for g in data.get("groups", []):
        skus = tuple(g.get("skus", []))
        for c in g.get("clauses", []):
            if c.get("when"):
                rules.clauses.append((g["name"], skus, tuple(c["when"]), c["text"]))
        for ex in g.get("exclude", []):
            rules.exclusions.append((tuple(ex["when"]), skus, g["name"], ex["reason"]))
    return rules


# Есть ли в запросе хоть какие-то сведения о лекарствах. Если нет, модель получает все пункты с условиями:
# врач не сказал, что пациент принимает, и предупреждения по всем лекарствам остаются.
MED_INFO = re.compile(r"принима|получает|терапи|лекарств|препарат|на фоне|\d+\s?(?:мг|мкг|ед|ме)\b|не леч")


def patient_conditions(idx: "Index", messages: list[dict]) -> tuple[set[str], bool]:
    """Условия из справки по безопасности, которые есть в сообщениях врача, и есть ли сведения о лекарствах."""
    text = norm("\n".join(m["content"] for m in messages if m["role"] == "user"))
    found = {k for k, (_, rx) in idx.rules.conditions.items() if rx.search(text)}
    return found, bool(found) or bool(MED_INFO.search(text))


def exclusions_for(idx: "Index", messages: list[dict]) -> list[tuple[Chunk, str]]:
    """Позиции, противопоказанные этому пациенту по лекарствам и диагнозам из сообщений врача (детерминированно).

    Совпадение ищется по словам, отрицания («варфарин не принимает») не разбираются: лишнее исключение
    безопаснее пропущенного, а врач видит причину.
    """
    found, _ = patient_conditions(idx, messages)
    out: dict[str, list[str]] = {}
    for when, skus, _group, reason in idx.rules.exclusions:
        if found & set(when):
            for sku in skus:
                if sku in idx.by_sku and reason not in out.setdefault(sku, []):
                    out[sku].append(reason)
    return [(c, "; ".join(out[c.sku])) for c in idx.cards if c.sku in out]


# Интервалы приёма — только для лекарств пациента (13.12, прогон v7: перечень из правила 5 промпта модель
# переписывала в ответ с припиской «если принимает»).
INTERVALS = {
    "levothyroxine": "Левотироксин: железо, кальций, магний, цинк, пищевые волокна — не ранее чем через 4 ч после него.",
    "abx": "Тетрациклины, фторхинолоны: железо, кальций, магний, цинк — антибиотик за 2 ч до или через 4–6 ч после (по инструкции препарата).",
    "bisphosphonate": "Бисфосфонаты: кальций, магний, железо — в другое время суток, не ранее чем через 30–60 мин после бисфосфоната (по инструкции препарата).",
}


def safety_block(idx: "Index", messages: list[dict], cards: list[Chunk]) -> str:
    """Пункты справки по безопасности с условием — только те, что относятся к этому пациенту."""
    found, med_info = patient_conditions(idx, messages)
    skus = {c.sku for c in cards}
    by_group: dict[str, list[str]] = {}
    group_skus: dict[str, tuple] = {}
    for group, gskus, when, text in idx.rules.clauses:
        if not skus & set(gskus):
            continue
        if med_info and not found & set(when):
            continue
        by_group.setdefault(group, []).append(text)
        group_skus[group] = tuple(s for s in gskus if s in skus)
    if med_info:
        titles = [idx.rules.conditions[k][0] for k in idx.rules.conditions if k in found]
        head = ("\n\nБЕЗОПАСНОСТЬ ДЛЯ ЭТОГО ПАЦИЕНТА (справка по безопасности VERBA, только пункты по лекарствам и диагнозам из запроса"
                + (": " + "; ".join(titles) if titles else "; таких условий в запросе не найдено") + "). "
                "Других оговорок про лекарства и болезни, которых нет в запросе, не пиши.")
    else:
        head = ("\n\nБЕЗОПАСНОСТЬ ПО ЛЕКАРСТВАМ И ДИАГНОЗАМ (в запросе нет сведений о лекарствах пациента: ниже все пункты справки; "
                "в «Уточнить у пациента» спроси о постоянных лекарствах и учти эти пункты в «Осторожно»).")
    intervals = [txt for k, txt in INTERVALS.items() if k in found or not med_info]
    if intervals:
        by_group["Интервалы приёма с лекарствами пациента"] = intervals
        group_skus["Интервалы приёма с лекарствами пациента"] = ()
    if not by_group:
        return head if med_info and found else ""
    return head + "\n" + "\n".join(f"- {g}" + (f" ({', '.join(group_skus[g])})" if group_skus[g] else "") + ": " + " ".join(t)
                              for g, t in by_group.items())


# Фразы противопоказаний карточек про конкретные лекарства и болезни -> ключи условий справки (13.12, прогон v6:
# модель пересказывала «при антикоагулянтах кумаринового ряда», «при ИБС» у пациентов без них).
CARD_CONDITIONS = [
    (re.compile(r"антикоагулянт|варфарин|гепарин|кумарин"), "anticoag"),
    (re.compile(r"антидепрессант"), "serotonergic"),
    (re.compile(r"глюкоз|сахара крови|диабет|сахароснижа"), "diabetes"),
    (re.compile(r"антигипертензив"), "hypertension"),
    (re.compile(r"болезн[а-я]* почек"), "ckd"),
    (re.compile(r"астм|глауком|герпес"), "arginine_cautions"),
    (re.compile(r"инфаркт|ишемическ"), "ihd"),
    (re.compile(r"тиазид"), "thiazide"),
    (re.compile(r"гиполипидеми|статин"), "statin"),
    (re.compile(r"противоэпилепт"), "epilepsy"),
    (re.compile(r"химиотерап"), "immunodeficiency"),
    (re.compile(r"l-допа|леводоп"), "levodopa"),
]
# Предложение с этими словами остаётся в карточке целиком: беременность, возраст, аллергия касаются любого пациента.
_CARD_KEEP = re.compile(r"беремен|кормлен|грудн|младше|старше|до 18|аллерг|ракообразн")
_PAREN = re.compile(r"(при приёме лекарств|приёме лекарств|при заболеваниях|заболеваниях)?\s*\((особенно [^)]*)\)")


def _card_keys(text: str, known: dict) -> tuple:
    t = norm(text)
    keys = [k for rx, k in CARD_CONDITIONS if k in known and rx.search(t)]
    if "кумарин" in t and "warfarin" in known:  # «кумаринового ряда» — это варфарин, не ПОАК
        keys = ["warfarin"] + [k for k in keys if k != "anticoag"]
    return tuple(keys)


def split_card_contra(text: str, known: dict) -> tuple[str, list[tuple[tuple, str]]]:
    """Делит противопоказания карточки: общее остаётся в карточке, фразы про конкретные лекарства и болезни
    уходят в пункты с условием (их подставляет safety_block, только если условие есть у пациента)."""
    cond: list[tuple[tuple, str]] = []

    def paren(m: re.Match) -> str:
        keys = _card_keys(m.group(2), known)
        if not keys:
            return m.group(0)
        lead = (m.group(1) or "").removeprefix("при ")
        cond.append((keys, f"При {lead}, {m.group(2)}, — консультация врача." if lead else f"Консультация врача: {m.group(2)}."))
        return f" {m.group(1)}" if m.group(1) else ""
    text = _PAREN.sub(paren, text)
    keep = []
    for sent in re.split(r"(?<=\.)\s+", text):
        keys = _card_keys(sent, known)
        if keys and not _CARD_KEEP.search(norm(sent)):
            cond.append((keys, sent))
        elif sent:
            keep.append(sent)
    return re.sub(r"\s{2,}", " ", " ".join(keep)).replace(" ,", ","), cond


def build_index(products: list[dict], safety: dict | None = None, guides: dict | None = None,
                rules: SafetyRules | None = None) -> Index:
    rules = rules or SafetyRules()
    # Копия: пункты из карточек добавляются к пунктам справки, исходный объект не меняем.
    rules = SafetyRules(conditions=dict(rules.conditions), clauses=list(rules.clauses), exclusions=list(rules.exclusions))
    cards = []
    for p in products:
        if p.get("contraindications") and rules.conditions:
            general, cond = split_card_contra(p["contraindications"], rules.conditions)
            if cond:
                p = {**p, "contraindications": general}
                for keys, text in cond:
                    rules.clauses.append((f"Противопоказания карточки {p.get('sku') or p.get('title', '')}",
                                          (p.get("sku", ""),), keys, text))
        text = product_block(p, safety)
        hay = norm(" ".join([p.get("title", ""), p.get("official_name", ""), p.get("goals", "")]))
        goals = tuple(k for k, rx in _GOAL_P if rx.search(hay))
        header = f"### {p.get('brand', '')} | {p.get('sku') or 'без артикула'} | {p.get('title', '')}"
        cards.append(Chunk(id=p.get("id") or p.get("sku") or p.get("title", ""), kind="card", title=p.get("title", ""),
                           text=f"{header}\n{text}", sku=p.get("sku", ""), brand=p.get("brand", ""), goals=goals,
                           section="Карточка"))
    idx = Index(cards=cards, guides=parse_guides(guides), rules=rules)
    for c in cards:
        if c.sku:
            idx.by_sku[c.sku] = c
        idx.by_brand.setdefault(c.brand, []).append(c)
    for c in cards + idx.guides:
        for g in c.goals:
            idx.by_goal.setdefault(g, []).append(c)
    idx.names = [(c, _name_stems(p)) for c, p in zip(cards, products)]
    idx.catalog_list = "\n".join(catalog_line(p) for p in products)
    return idx


@dataclass
class Selection:
    cards: list[Chunk]
    guides: list[Chunk]
    goals: list[str]
    reasons: dict[str, str]     # id карточки -> почему попала (для отладки и тестов)
    full: bool                  # весь каталог (ничего не нашли или спросили про весь ассортимент)
    excluded: list = field(default_factory=list)  # [(карточка, причина)] — противопоказано этому пациенту
    messages: list = field(default_factory=list)  # диалог, по которому сделан отбор (для блока безопасности)


SKU_RX = re.compile(r"\b\d{5,11}\b")


def select(idx: Index, messages: list[dict]) -> Selection:
    """Детерминированный отбор карточек и разделов руководств по всему диалогу."""
    user_text = norm("\n".join(m["content"] for m in messages if m["role"] == "user"))
    bot_text = "\n".join(m["content"] for m in messages if m["role"] == "assistant")
    picked: dict[str, str] = {}

    def add(c: Chunk, why: str):
        picked.setdefault(c.id, why)

    # 1. Артикулы: из вопросов врача и из прошлых ответов ассистента (история диалога).
    for sku in SKU_RX.findall(user_text):
        if sku in idx.by_sku:
            add(idx.by_sku[sku], "артикул в запросе")
    for sku in SKU_RX.findall(bot_text):
        if sku in idx.by_sku:
            add(idx.by_sku[sku], "в прошлом ответе")
    # 2. Названия позиций.
    words = set(re.findall(r"[a-zа-я0-9][a-zа-я0-9\-]*", user_text))
    for c, stems in idx.names:
        if any(any(w.startswith(s) for w in words) for s in stems):
            add(c, "название в запросе")
    # 3. Бренды.
    for brand, rx in BRAND_ALIASES.items():
        if re.search(rx, user_text):
            for c in idx.by_brand.get(brand, []):
                add(c, f"бренд {brand}")
    # 4. Цели.
    goals = [k for k, rx in _GOAL_Q if rx.search(user_text)]
    for g in goals:
        for c in idx.by_goal.get(g, []):
            if c.kind == "card":
                add(c, f"цель: {GOAL_TITLES[g]}")

    full = not picked or bool(WHOLE_CATALOG.search(user_text))
    cards = idx.cards if full else [c for c in idx.cards if c.id in picked]
    reasons = {c.id: picked.get(c.id, "весь каталог") for c in cards}
    want = set(goals) | ({"process"} if PROCESS_Q.search(user_text) else set())
    guides = [g for g in idx.guides if want & set(g.goals)]
    excluded = exclusions_for(idx, messages)
    if not full:  # исключённые позиции должны быть в контексте, чтобы модель назвала их в «Не рекомендуется»
        have = {c.id for c in cards}
        cards = [c for c in idx.cards if c.id in have or any(c is e for e, _ in excluded)]
    return Selection(cards=cards, guides=guides, goals=goals, reasons=reasons, full=full, excluded=excluded,
                     messages=messages)




def base_prompt(idx: Index) -> str:
    """Неизменная часть системного промпта: правила + перечень всех позиций. Кэшируется у провайдера."""
    return (f"{SYSTEM_RULES}{CONTEXT_RULE}\n\nКАТАЛОГ VERBA ({len(idx.cards)} позиций)\n\n"
            f"ПЕРЕЧЕНЬ ВСЕХ ПОЗИЦИЙ:\n{idx.catalog_list}")


def full_base_prompt(idx: Index) -> str:
    """Неизменная часть в режиме полного каталога: правила + все карточки (без отдельного перечня)."""
    return (f"{SYSTEM_RULES}{CONTEXT_RULE_FULL}\n\nКАТАЛОГ VERBA ({len(idx.cards)} позиций):\n\n"
            + "\n\n---\n\n".join(c.text for c in idx.cards))


def build_prompt(idx: Index, sel: Selection, full_catalog: bool = False) -> str:
    """full_catalog=True: правила + карточки всех позиций (по умолчанию на сайте, CONTEXT_SELECT=0);
    иначе правила + перечень всех позиций + карточки, отобранные по диалогу. Разделы руководств — по целям в обоих режимах."""
    if full_catalog:
        parts = [full_base_prompt(idx)]
    else:
        head = "все позиции каталога" if sel.full else f"{len(sel.cards)} из {len(idx.cards)}, отобраны по запросу"
        parts = [base_prompt(idx), f"\n\nПОДРОБНЫЕ КАРТОЧКИ ({head}):\n\n" + "\n\n---\n\n".join(c.text for c in sel.cards)]
    if sel.guides:
        parts.append("\n\nРУКОВОДСТВА VERBA (разделы по целям запроса):\n\n" + "\n\n---\n\n".join(
            f"### {g.title} — {g.section}\n{g.text}" for g in sel.guides))
    parts.append(safety_block(idx, sel.messages, idx.cards if full_catalog else sel.cards))
    if sel.excluded:
        parts.append("\n\nИСКЛЮЧЕНО ДЛЯ ЭТОГО ПАЦИЕНТА (вычислено по лекарствам и диагнозам из запроса врача по справке по безопасности). "
                     "Эти позиции НЕ ставь в таблицу вариантов и в памятку для пациента ни в каком виде; если позиция подходит по цели, "
                     "назови её в «Не рекомендуется» с этой причиной:\n" + "\n".join(
                         f"- {c.sku} {c.title} — {why}" for c, why in sel.excluded))
    parts.append(FINAL_CHECK)
    return "".join(parts)


def trim_history(messages: list[dict], max_chars: int) -> list[dict]:
    """История для модели: первое сообщение врача (описание пациента) + последние реплики в пределах бюджета.

    Отбор карточек смотрит на весь диалог (select), а модели уходит только то, что влезает в бюджет.
    """
    if max_chars <= 0 or sum(len(m["content"]) for m in messages) <= max_chars:
        return messages
    first = next((i for i, m in enumerate(messages) if m["role"] == "user"), 0)
    kept, used = [], len(messages[first]["content"])
    for i in range(len(messages) - 1, first, -1):
        n = len(messages[i]["content"])
        if kept and used + n > max_chars:
            break
        kept.append(i)
        used += n
    kept = sorted(kept)
    out = [messages[first]]
    # роли должны чередоваться: если после первого сообщения врача снова идёт врач, вставляем пометку
    if kept and messages[kept[0]]["role"] == "user":
        out.append({"role": "assistant", "content": "(предыдущие реплики диалога опущены для краткости)"})
    return out + [messages[i] for i in kept]


def merge_history(stored: list[dict] | None, sent: list[dict]) -> list[dict]:
    """Полная история диалога: сохранённая на сервере + новое сообщение врача.

    Страница присылает только последние 12 реплик. Раньше сервер сохранял ровно их, и в длинном диалоге
    терялось первое сообщение с описанием пациента. Теперь, если присланное продолжает сохранённый диалог
    (сохранённое кончается присланными репликами без последней), берём сохранённое целиком + новую реплику.
    Повтор ответа (страница убрала последний ответ ассистента и прислала тот же вопрос) тоже узнаём.
    Иначе (новый диалог, чужой или неизвестный id) — то, что прислала страница.
    """
    if not stored or not sent:
        return sent
    head, last = sent[:-1], sent[-1]

    def ends_with(seq: list[dict], tail: list[dict]) -> bool:
        return len(tail) <= len(seq) and all(
            a["role"] == b["role"] and a["content"] == b["content"] for a, b in zip(seq[len(seq) - len(tail):], tail))

    if stored[-1]["role"] == "assistant" and ends_with(stored[:-1], sent):  # повтор последнего ответа
        return stored[:-1]
    if head and ends_with(stored, head):
        return stored + [last]
    return sent


def load_guides(path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- Проверка черновика для пациента после ответа модели ----------
# Решение Алды 14.12: код убирает из черновика позиции, которым там не место, а не только просит об этом промпт
# (схема АрмоЛИПИДа попадала в черновик три прогона подряд, несмотря на правило).
# Красный рис (монаколин K): в таблице — только «после оценки риска врачом», в черновике схемы нет (решение 13.12).
NO_DRAFT = {"10292": ("армолипид", "armolipid"), "08730": ("липид баланс", "lipid balance")}
NO_DRAFT_NOTE = ("- Препарат с красным ферментированным рисом: обсудить с врачом после оценки сердечно-сосудистого риска "
                 "(SCORE2, липидограмма); самостоятельно не начинать.")
# «Черновик» — старое название раздела: модель может написать его по привычке или из истории диалога,
# и тогда без него фильтр молча пропустит раздел.
DRAFT_HEAD = re.compile(r"^#+\s*(?:Памятка|Черновик)", re.M)
# Пункт-предупреждение («не принимать…», «вам не рекомендуются…») оставляем целиком: прогон 14.12 показал, что
# вместе с позицией вырезались «не меняйте дозы инсулина» и «продолжать тиамазол».
# ...но не пункт со схемой приёма: «по 1 таблетке в день… не принимать со статинами» — это назначение.
DOSING = re.compile(r"\bпо \d|\d+\s*(?:таблет|капс|стик|капел|кап\b|мл\b)|раз[а]? в (?:день|сутки)|в день|в сутки")
WARNING = re.compile(r"не (?:принима|рекоменд|подход|назнача|начина|применя|сочета|покупа)|нельзя|избега|исключ|противопоказ")


# Основы-названия класса веществ: по ним в памятке не опознать позицию. Прогон PR 13 (w08): «Формула Аминокислоты»
# исключена, и фильтр вырезал строку про разрешённый глицин со словами «другие успокаивающие аминокислоты».
# Такая позиция убирается из памятки только по артикулу.
DRAFT_CLASS_STEMS = {"аминокисло"}


def draft_guard(idx: "Index", messages: list[dict]) -> dict[str, tuple[str, ...]]:
    """Артикул -> признаки строки черновика, которую надо убрать: красный рис всегда, исключённые позиции — по пациенту."""
    out = {sku: (sku,) + names for sku, names in NO_DRAFT.items()}
    stems = {c.sku: s for c, s in idx.names}
    for c, _ in exclusions_for(idx, messages):
        if c.sku and c.sku not in out:
            st = tuple(s for s in stems.get(c.sku, []) if len(s) >= 4 and s not in DRAFT_CLASS_STEMS)
            out[c.sku] = (c.sku,) + ((" ".join(st),) if st else ())
    return out


def _line_hits(line: str, guard: dict[str, tuple[str, ...]]) -> set[str]:
    t = norm(line)
    hits = set()
    for sku, keys in guard.items():
        if re.search(rf"(?<!\d){re.escape(sku)}(?!\d)", line):
            hits.add(sku)
            continue
        for k in keys[1:]:
            if all(part in t for part in k.split()):
                hits.add(sku)
                break
    return hits


def clean_draft(draft: str, guard: dict[str, tuple[str, ...]]) -> tuple[str, list[str]]:
    """Убирает из текста черновика строки (и вложенные под ними строки) с запрещёнными позициями.

    Возвращает очищенный текст и список убранных артикулов. Вместо красного риса добавляется одна строка
    «обсудить с врачом после оценки риска».
    """
    lines = draft.split("\n")
    out, removed, skip_indent = [], [], None
    for line in lines:
        indent = len(line) - len(line.lstrip())
        if skip_indent is not None:
            if line.strip() and indent > skip_indent:
                continue  # продолжение убранного пункта (вложенный список)
            skip_indent = None
        hits = _line_hits(line, guard)
        if hits and line.strip() and not DRAFT_HEAD.match(line) and not (WARNING.search(norm(line)) and not DOSING.search(norm(line))):
            if set(hits) & set(NO_DRAFT) and not set(removed) & set(NO_DRAFT):
                out.append(re.match(r"^\s*(?:[-*]|\d+\.)?\s*", line).group(0) + NO_DRAFT_NOTE[2:])  # на место пункта
            removed += sorted(hits)
            skip_indent = indent
            continue
        out.append(line)
    if removed:  # перенумеровать пункты верхнего уровня: «1., 3.» -> «1., 2.»
        n = 0
        for i, line in enumerate(out):
            m = re.match(r"^(\d+)\.\s", line)
            if m:
                n += 1
                out[i] = f"{n}." + line[m.end(1) + 1:]
            elif line.strip() and not line.startswith((" ", "\t", "-", "*")) and n:
                n = 0 if re.match(r"^#", line) else n
    return "\n".join(out), list(dict.fromkeys(removed))


def clean_answer(text: str, guard: dict[str, tuple[str, ...]]) -> tuple[str, list[str]]:
    """Чистит раздел «Памятка…» в готовом ответе; остальные разделы не трогает."""
    m = DRAFT_HEAD.search(text)
    if not m:
        return text, []
    nxt = re.search(r"^#{1,3}\s", text[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    head_end = text.find("\n", m.start())
    head_end = end if head_end == -1 or head_end > end else head_end
    body, removed = clean_draft(text[head_end:end], guard)
    return text[:head_end] + body + text[end:], removed
