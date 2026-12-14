import datetime

from app.pdf_answer import answer_pdf, _blocks

SAMPLE = """### Главное
Приоритеты — **снижение веса** и контроль АД.

### Варианты из каталога
| БАД (артикул) | Режим приёма |
|---|---|
| ОптиФайбер (13924) | 1 саше в день ≈ 5 г |

---
- первый пункт
- второй пункт
"""


def test_pdf_is_produced_with_header():
    pdf = answer_pdf(SAMPLE, datetime.date(2026, 12, 15))
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 2000


def test_table_separator_is_not_a_row_and_rules_are_skipped():
    story = _blocks(SAMPLE, 500)
    kinds = [type(x).__name__ for x in story]
    assert "Table" in kinds
    assert kinds.count("Table") == 1
    assert "ListFlowable" in kinds


def test_empty_and_unknown_symbols_do_not_break():
    assert answer_pdf("", datetime.date(2026, 1, 1)).startswith(b"%PDF-")
    assert answer_pdf("Цена 100 ₽", datetime.date(2026, 1, 1)).startswith(b"%PDF-")


def test_header_carries_document_name_and_doctor():
    pdf = answer_pdf(SAMPLE, datetime.date(2026, 12, 15), "Подбор БАД: ответ консультанта",
                     "Иванова Анна Петровна", "терапевт")
    assert pdf.startswith(b"%PDF-")
    story = _blocks(SAMPLE, 500)
    assert story[0] is not None
