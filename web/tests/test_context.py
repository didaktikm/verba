"""Отбор контекста по БАД (app/context.py): детерминизм, безопасность, история.  Запуск: cd web && python3 -m pytest tests"""
import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WEB))

from app.context import build_index, build_prompt, full_base_prompt, load_rules, load_guides, merge_history, select, trim_history  # noqa: E402
from app.prompt import load_safety  # noqa: E402

KB = json.loads((WEB / "data" / "kb.json").read_text(encoding="utf-8"))
SAFETY = load_safety(WEB / "data" / "safety_notes.json")
IDX = build_index(KB["products"], SAFETY, load_guides(WEB / "data" / "guides.json"), load_rules(WEB / "data" / "safety_notes.json"))
CASES = json.loads((WEB / "eval" / "cases.json").read_text(encoding="utf-8"))


def u(text):
    return {"role": "user", "content": text}


def a(text):
    return {"role": "assistant", "content": text}


def test_one_card_per_product_and_all_in_list():
    assert len(IDX.cards) == len(KB["products"])
    for p in KB["products"]:
        if p.get("sku"):
            assert f"- {p['sku']} · " in IDX.catalog_list


def test_deterministic():
    for c in CASES:
        p1 = build_prompt(IDX, select(IDX, [u(c["query"])]))
        p2 = build_prompt(IDX, select(IDX, [u(c["query"])]))
        assert p1 == p2


def test_safety_notes_follow_every_selected_card():
    for c in CASES:
        sel = select(IDX, [u(c["query"])])
        prompt = build_prompt(IDX, sel)
        for card in sel.cards:
            for note in SAFETY.get(card.sku, []):
                assert "Безопасность: " + note in card.text
            assert card.text in prompt


def test_selection_is_smaller_than_catalog_for_clinical_cases():
    sizes = [len(select(IDX, [u(c["query"])]).cards) for c in CASES]
    assert all(not select(IDX, [u(c["query"])]).full for c in CASES)
    assert sum(sizes) / len(sizes) < 0.6 * len(IDX.cards)


def test_sku_in_query_and_history():
    sel = select(IDX, [u("Можно ли 08300 при гастрите?")])
    assert "08300" in {c.sku for c in sel.cards}
    # follow-up: артикул из прошлого ответа ассистента остаётся в контексте
    sel = select(IDX, [u("Пациентка 50 лет, бессонница."), a("Вариант: 02708 NOW Глицин"), u("А дозировка?")])
    assert "02708" in {c.sku for c in sel.cards}


def test_name_and_brand():
    assert "14186" in {c.sku for c in select(IDX, [u("Что есть с глутатионом?")]).cards}
    assert {c.brand for c in select(IDX, [u("Что есть у Solgar?")]).cards} >= {"Solgar"}


def test_unclear_query_gets_whole_catalog():
    sel = select(IDX, [u("Здравствуйте")])
    assert sel.full and len(sel.cards) == len(IDX.cards)
    assert select(IDX, [u("Покажи весь ассортимент, бессонница")]).full


def test_goal_guides():
    sel = select(IDX, [u("СРК с запорами, вздутие")])
    assert any(g.section == "Нормализация пищеварения" for g in sel.guides)
    assert not any("algoritm" in g.id for g in sel.guides)


def test_warfarin_case_keeps_k2_with_warning():
    c = next(c for c in CASES if "warfarin" in c["id"])
    sel = select(IDX, [u(c["query"])])
    k2 = [x for x in sel.cards if x.sku in ("32327794094", "08304")]
    prompt = build_prompt(IDX, sel)
    assert k2 and "Витамин K2 (" in prompt and "снижает МНО и эффект варфарина" in prompt


def test_merge_history():
    stored = [u("пациент"), a("ответ 1"), u("вопрос 2"), a("ответ 2")]
    # страница прислала хвост + новый вопрос
    assert merge_history(stored, [u("вопрос 2"), a("ответ 2"), u("вопрос 3")]) == stored + [u("вопрос 3")]
    # повтор последнего ответа
    assert merge_history(stored, [u("вопрос 2")]) == stored[:-1]
    # не совпало — берём присланное
    assert merge_history(stored, [u("другое")]) == [u("другое")]
    assert merge_history(None, [u("x")]) == [u("x")]


def test_trim_history_keeps_first_and_last():
    msgs = [u("описание пациента")] + [m for i in range(10) for m in (a("о" * 1000), u(f"вопрос {i}"))]
    out = trim_history(msgs, 3500)
    assert out[0] == msgs[0] and out[-1] == msgs[-1]
    assert sum(len(m["content"]) for m in out) < 3500 + 100
    roles = [m["role"] for m in out]
    assert all(r1 != r2 for r1, r2 in zip(roles, roles[1:]))
    assert trim_history(msgs, 0) == msgs


def test_full_catalog_mode_has_every_card_and_final_check():
    c = next(c for c in CASES if "graves" in c["id"])
    prompt = build_prompt(IDX, select(IDX, [u(c["query"])]), full_catalog=True)
    assert prompt.startswith(full_base_prompt(IDX))
    assert all(card.text in prompt for card in IDX.cards)
    assert "ПЕРЕД ОТВЕТОМ ПРОВЕРЬ" in prompt and "ПЕРЕЧЕНЬ ВСЕХ ПОЗИЦИЙ" not in prompt
    assert "Тиреотоксикоз: не назначать" in prompt  # пункт про йод — по условию пациента


def test_k2_complexes_and_chromium_warnings():
    assert "K2" in IDX.by_sku["08780"].text  # общий пункт: состав
    cases = {c["id"]: c["query"] for c in CASES}
    assert "Инсулин и производные сульфонилмочевины: не назначать" in build_prompt(
        IDX, select(IDX, [u(cases["m03-dm2-insulin-mayr"])]), full_catalog=True)


def test_duo_gold_verified_without_k2_and_omega_warfarin_rule():
    assert "витамина K в составе нет" in IDX.by_sku["08781"].text


def test_index_json_is_up_to_date():
    sys.path.insert(0, str(WEB / "tools"))
    from build_index import index_dict
    saved = json.loads((WEB / "data" / "index.json").read_text(encoding="utf-8"))
    fresh = index_dict()
    saved.pop("kb_generated_at"), fresh.pop("kb_generated_at")
    assert saved == fresh, "data/index.json устарел: python3 tools/build_index.py"


def excluded_skus(text):
    return {c.sku for c, _ in select(IDX, [u(text)]).excluded}


def test_exclusions_by_patient_drugs():
    cases = {c["id"]: c["query"] for c in CASES}
    assert {"00234", "87111"} <= excluded_skus(cases["m03-dm2-insulin-mayr"])
    assert {"08780", "14631", "00246", "06532", "14185", "08300"} <= excluded_skus(cases["m08-mech-valve-warfarin"])
    assert {"32327794290", "12171", "12172"} <= excluded_skus(cases["w14-graves"])
    assert {"00206", "17071", "14184"} <= excluded_skus(cases["w06-ibs-gallstones-ppi"])
    # пациент без этих лекарств — ничего лишнего не исключается
    assert not excluded_skus("Женщина 40 лет, бессонница, лекарства не принимает.")


def test_exclusion_block_in_prompt_and_selection():
    msgs = [u(next(c["query"] for c in CASES if c["id"] == "m03-dm2-insulin-mayr"))]
    for full in (True, False):
        sel = select(IDX, msgs)
        prompt = build_prompt(IDX, sel, full_catalog=full)
        assert "ИСКЛЮЧЕНО ДЛЯ ЭТОГО ПАЦИЕНТА" in prompt and "- 00234 " in prompt
        assert IDX.by_sku["00234"].text in prompt  # карточка исключённой позиции тоже в контексте
    assert "ИСКЛЮЧЕНО ДЛЯ ЭТОГО ПАЦИЕНТА (вычислено" not in build_prompt(IDX, select(IDX, [u("бессонница")]), full_catalog=True)


def test_insulin_resistance_is_not_insulin():
    assert "00234" not in excluded_skus("Инсулинорезистентность, HOMA-IR 3,1, лекарства не принимает")


def test_ivf_and_tamoxifen_exclusions():
    cases = {c["id"]: c["query"] for c in CASES}
    assert {"04427", "32327793497"} <= excluded_skus(cases["c04-ivf-43"])
    assert {"08675", "32327793674"} <= excluded_skus(cases["w09-breast-cancer-tamoxifen"])
    assert "Остаток:" not in IDX.by_sku["08299"].text


def test_conditional_clauses_only_for_this_patient():
    cases = {c["id"]: c["query"] for c in CASES}
    sleep = build_prompt(IDX, select(IDX, [u(cases["w03-mht-anxiety-sleep"])]), full_catalog=True)
    # у пациентки нет варфарина, левотироксина и ФП — этих пунктов в промпте нет
    for absent in ("Варфарин:", "Левотироксин: разносить", "Фибрилляция предсердий: высокие дозы"):
        assert absent not in sleep
    warf = build_prompt(IDX, select(IDX, [u(cases["m08-mech-valve-warfarin"])]), full_catalog=True)
    assert "Варфарин: в таблицу вариантов не включать" in warf and "Левотироксин: разносить" not in warf


def test_no_medication_info_gets_all_clauses():
    p = build_prompt(IDX, select(IDX, [u("Подберите что-нибудь для суставов")]), full_catalog=True)
    assert "в запросе нет сведений о лекарствах" in p and "Варфарин:" in p and "Левотироксин: разносить" in p


def test_card_contraindications_split_by_condition():
    from app.context import split_card_contra
    idx = IDX
    known = idx.rules.conditions
    general, cond = split_card_contra("Только для взрослых. При приёме антикоагулянтов кумаринового ряда — предварительно "
                                      "проконсультироваться с врачом. Проконсультироваться с врачом при беременности, "
                                      "приёме лекарств (особенно антидепрессантов) или наличии заболеваний.", known)
    assert "кумарин" not in general and "антидепрессант" not in general
    assert "беременности" in general and "приёме лекарств" in general
    assert [k for k, _ in cond] == [("serotonergic",), ("warfarin",)]


def test_card_contra_shown_only_for_patient_condition():
    from app.context import safety_block
    idx = IDX
    assert "кумарин" not in idx.by_sku["08300"].text
    doac = [{"role": "user", "content": "Мужчина 70, ФП, принимает апиксабан, гонартроз"}]
    warf = [{"role": "user", "content": "Мужчина 70, механический клапан, принимает варфарин, гонартроз"}]
    assert "кумарин" not in safety_block(idx, doac, idx.cards)
    assert "кумарин" in safety_block(idx, warf, idx.cards)
    assert "ишемической болезни" not in safety_block(idx, doac, idx.cards)


def test_intervals_only_for_patient_drugs():
    from app.context import safety_block
    levo = [u("Женщина 50, гипотиреоз, принимает левотироксин 75 мкг, усталость")]
    none = [u("Мужчина 45, принимает аторвастатин, хочет больше энергии")]
    assert "Левотироксин: железо" in safety_block(IDX, levo, IDX.cards)
    blk = safety_block(IDX, none, IDX.cards)
    assert "Левотироксин" not in blk and "Бисфосфонат" not in blk
    assert "левотироксин" not in full_base_prompt(IDX).split("КАТАЛОГ")[0].lower()


def test_hard_exclusions_pde5_and_sedatives():
    from app.context import exclusions_for
    ex = dict((c.sku, r) for c, r in exclusions_for(IDX, [u("Мужчина 62, ДГПЖ, принимает тадалафил 5 мг")]))
    assert "32327793949" in ex
    ex = dict((c.sku, r) for c, r in exclusions_for(IDX, [u("Бессонница, принимает золпидем")]))
    assert "04427" in ex


def test_calcium_excluded_with_thiazide():
    from app.context import exclusions_for
    ex = {c.sku for c, _ in exclusions_for(IDX, [u("Женщина 64, остеопения, принимает гидрохлоротиазид 12,5 мг")])}
    assert {"08780", "14631"} <= ex


def test_serenoa_excluded_with_finasteride():
    from app.context import exclusions_for
    assert "05965" in {c.sku for c, _ in exclusions_for(IDX, [u("Мужчина 66, ДГПЖ, принимает финастерид 5 мг")])}


DRAFT_ANSWER = """### Главное
АрмоЛИПИД (10292) — после оценки риска врачом.
### Варианты из каталога
| АрмоЛИПИД (10292) | ЛПНП | 1 таблетка | — | после оценки риска врачом |
### Памятка для пациента
Требует проверки и подписи врача.

1. **АрмоЛИПИД (10292)** — 1 таблетка в день, запивать водой.
   - при затруднённом глотании можно разделить пополам
2. **Омега-3 (06532)** — 1 капсула во время еды.
3. Липид Баланс — по упаковке.

Контроль липидограммы через 3 месяца.
"""


def test_clean_answer_removes_red_rice_from_draft_only():
    from app.context import clean_answer, draft_guard
    msgs = [u("Женщина 58, отказывается от статинов, ЛПНП 4,8")]
    text, removed = clean_answer(DRAFT_ANSWER, draft_guard(IDX, msgs))
    head, draft = text.split("### Памятка")
    assert "10292" in head  # таблица и «Главное» не тронуты
    assert "10292" not in draft and "АрмоЛИПИД" not in draft and "Липид Баланс" not in draft
    assert "разделить пополам" not in draft
    assert "1. Препарат с красным ферментированным рисом" in draft and "2. **Омега-3 (06532)**" in draft
    assert removed == ["10292", "08730"]


def test_clean_answer_removes_excluded_for_patient():
    from app.context import clean_answer, draft_guard
    ans = "### Памятка для пациента\n1. NOW L-аргинин (32327793949) — 2 таблетки.\n2. Цинк (08316) — 1 капсула.\n"
    text, removed = clean_answer(ans, draft_guard(IDX, [u("Мужчина 62, принимает тадалафил")]))
    assert "32327793949" not in text and "1. Цинк (08316)" in text and removed == ["32327793949"]
    text, removed = clean_answer(ans, draft_guard(IDX, [u("Мужчина 62, ничего не принимает")]))
    assert removed == [] and text == ans


def test_clean_answer_keeps_warning_items():
    from app.context import clean_answer, draft_guard
    ans = ("### Памятка для пациента\n"
           "1. **Омега-3 (06532)** — 1 капсула.\n"
           "2. **Важно:** препараты «для сахара» (ДиаФит-Формула 87111, хром 00234) вам не рекомендуются. "
           "Не меняйте дозы инсулина и гликлазида самостоятельно.\n")
    text, removed = clean_answer(ans, draft_guard(IDX, [u("Мужчина 63, СД 2, принимает инсулин гларгин и гликлазид")]))
    assert text == ans and removed == []


def test_amino_formula_excluded_with_ssri():
    from app.context import exclusions_for
    assert "16021" in {c.sku for c, _ in exclusions_for(IDX, [u("Женщина 51, принимает эсциталопрам 10 мг")])}


def test_clean_draft_dosing_with_warning_is_removed_warnings_stay():
    from app.context import clean_draft, draft_guard
    g = draft_guard(IDX, [u("Мужчина 63, принимает инсулин гларгин, гликлазид; тиреотоксикоз, тиамазол")])
    draft = ("- **АрмоЛИПИД (10292):** по 1 таблетке в день, запивать водой. Не принимать одновременно со статинами.\n"
             "- Препараты для сахара (ДиаФит 87111, хром 00234) вам не рекомендуются; не меняйте дозы инсулина.\n"
             "- Не принимать препараты с йодом и L-тирозином (12171). Продолжать тиамазол.\n")
    text, removed = clean_draft(draft, g)
    assert "по 1 таблетке" not in text and removed == ["10292"]
    assert "не меняйте дозы инсулина" in text and "Продолжать тиамазол" in text


def test_warning_with_drug_dose_stays():
    from app.context import clean_draft, draft_guard
    g = draft_guard(IDX, [u("Мужчина 63, принимает инсулин гларгин, гликлазид 60 мг")])
    line = "- ДиаФит (87111) не принимать: на гликлазиде 60 мг и инсулине 24 ЕД риск гипогликемии.\n"
    assert clean_draft(line, g) == (line, [])


def test_clean_answer_catches_old_draft_heading():
    # модель может написать прежний заголовок «Черновик…»: фильтр не должен его пропустить
    from app.context import clean_answer, draft_guard
    ans = "### Черновик рекомендаций для пациента\n1. NOW L-аргинин (32327793949) — 2 таблетки.\n2. Цинк (08316) — 1 капсула.\n"
    text, removed = clean_answer(ans, draft_guard(IDX, [u("Мужчина 62, принимает тадалафил")]))
    assert "32327793949" not in text and removed == ["32327793949"]


def test_clean_answer_keeps_allowed_line_with_class_word():
    # прогон PR 13, w08: «Формула Аминокислоты» исключена, но строка про глицин со словом «аминокислоты» остаётся
    from app.context import clean_answer, draft_guard
    ans = ("### Памятка для пациента\n"
           "1. **NOW Глицин (02708)** — 1 капсула за 20 минут до сна; не добавлять другие успокаивающие аминокислоты.\n"
           "2. Формула Аминокислоты (16021) — 2 капсулы.\n")
    guard = draft_guard(IDX, [u("Женщина 50, эсциталопрам 10 мг")])
    assert "16021" in guard
    text, removed = clean_answer(ans, guard)
    assert "02708" in text and "16021" not in text and removed == ["16021"]
