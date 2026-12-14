"""PDF-версия ответа консультанта: шрифт и цвета сайта, текст выделяется и копируется.

Вход — markdown-текст ответа (тот же, что копируется кнопкой «Копировать»).
Разбираем только то, что модель реально пишет: заголовки, списки, таблицы, **жирный**.
"""
import datetime
import html
import re
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT_DIR = Path(__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont("ClearSans", str(FONT_DIR / "ClearSans-400.ttf")))
pdfmetrics.registerFont(TTFont("ClearSans-Medium", str(FONT_DIR / "ClearSans-500.ttf")))
pdfmetrics.registerFont(TTFont("ClearSans-Bold", str(FONT_DIR / "ClearSans-700.ttf")))
registerFontFamily("ClearSans", normal="ClearSans", bold="ClearSans-Bold", italic="ClearSans", boldItalic="ClearSans-Bold")

INK = colors.HexColor("#282828")
NAVY = colors.HexColor("#191e29")
PINE = colors.HexColor("#3d4a3e")
MUTED = colors.HexColor("#8a8a8a")
LINE = colors.HexColor("#d9d6d0")
SAND = colors.HexColor("#f4f2ee")

BODY = ParagraphStyle("body", fontName="ClearSans", fontSize=10.5, leading=15, textColor=INK, spaceAfter=4)
HEAD = ParagraphStyle("head", fontName="ClearSans-Medium", fontSize=12.5, leading=17, textColor=PINE, spaceBefore=10, spaceAfter=4)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9, leading=12, spaceAfter=0)
CELL_HEAD = ParagraphStyle("cell_head", parent=CELL, fontName="ClearSans-Medium")

# Символов, которых нет в шрифте Clear Sans, заменяем на близкие по смыслу.
_SUBSTITUTE = {"₽": "руб.", "≈": "~"}
_LIST = re.compile(r"^\s*([-*•]|\d+[.)])\s+")
_HEADING = re.compile(r"^(#{1,4})\s+(.*)")
_SEPARATOR = re.compile(r":?-{2,}:?")


def _inline(text: str) -> str:
    out = html.escape(text, quote=False)
    for bad, good in _SUBSTITUTE.items():
        out = out.replace(bad, good)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"`([^`]+)`", r"<font name='ClearSans-Medium'>\1</font>", out)
    return out


def _table(rows: list[list[str]], width: float) -> Table:
    ncol = max(len(r) for r in rows)
    data = []
    for r_idx, row in enumerate(rows):
        style = CELL_HEAD if r_idx == 0 else CELL
        cells = [Paragraph(_inline(c), style) for c in row] + [Paragraph("", style)] * (ncol - len(row))
        data.append(cells)
    table = Table(data, colWidths=[width / ncol] * ncol, repeatRows=1)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("BACKGROUND", (0, 0), (-1, 0), SAND),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _blocks(markdown: str, width: float) -> list:
    lines = markdown.replace("\r\n", "\n").split("\n")
    story = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip() or re.fullmatch(r"\s*([-*_])\s*(\1\s*){2,}", line):  # пустая строка или «---»
            i += 1
            continue
        heading = _HEADING.match(line)
        if heading:
            story.append(Paragraph(_inline(heading.group(2).strip()), HEAD))
            i += 1
        elif line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(_SEPARATOR.fullmatch(c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                story.append(_table(rows, width))
                story.append(Spacer(1, 6))
        elif _LIST.match(line):
            ordered = bool(re.match(r"^\s*\d+[.)]", line))
            items = []
            while i < len(lines) and _LIST.match(lines[i]):
                items.append(_LIST.sub("", lines[i]).strip())
                i += 1
            story.append(ListFlowable(
                [ListItem(Paragraph(_inline(t), BODY), leftIndent=12) for t in items],
                bulletType="1" if ordered else "bullet", start=1 if ordered else None,
                leftIndent=14, bulletFontName="ClearSans", bulletFontSize=9,
            ))
        else:
            buf = []
            while i < len(lines) and lines[i].strip() and not (
                _HEADING.match(lines[i]) or lines[i].lstrip().startswith("|") or _LIST.match(lines[i])
            ):
                buf.append(lines[i].strip())
                i += 1
            story.append(Paragraph(_inline(" ".join(buf)), BODY))
    return story


def _decorate(canvas, doc, date_str: str) -> None:
    w, h = A4
    canvas.saveState()
    canvas.setFont("ClearSans-Medium", 9)
    canvas.setFillColor(NAVY)
    canvas.drawString(16 * mm, h - 12 * mm, "VERBA")
    canvas.setFont("ClearSans", 8)
    canvas.setFillColor(MUTED)
    canvas.drawRightString(w - 16 * mm, h - 12 * mm, f"Консультант · {date_str}")
    canvas.setStrokeColor(LINE)
    canvas.line(16 * mm, h - 14 * mm, w - 16 * mm, h - 14 * mm)
    canvas.line(16 * mm, 16 * mm, w - 16 * mm, 16 * mm)
    canvas.drawString(16 * mm, 11 * mm, "Поддержка решения, а не назначение. Решение принимает врач.")
    canvas.drawRightString(w - 16 * mm, 11 * mm, str(doc.page))
    canvas.restoreState()


DOC_TITLE = "Подбор БАД: ответ консультанта"
TITLE = ParagraphStyle("title", fontName="ClearSans-Medium", fontSize=17, leading=22, textColor=NAVY, spaceAfter=4)
META = ParagraphStyle("meta", fontName="ClearSans", fontSize=9.5, leading=13, textColor=MUTED, spaceAfter=12)


def answer_pdf(markdown: str, today: datetime.date, doc_title: str = DOC_TITLE,
               doctor_name: str = "", doctor_position: str = "") -> bytes:
    date_str = today.strftime("%d.%m.%Y")
    buf = BytesIO()
    margin = 16 * mm
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=22 * mm, bottomMargin=22 * mm,
        title=f"{doc_title} — {date_str}", author="VERBA",
    )
    meta = " · ".join(x for x in (doctor_name.strip(), doctor_position.strip(), f"Дата: {date_str}") if x)
    story = [Paragraph(_inline(doc_title.strip() or DOC_TITLE), TITLE), Paragraph(_inline(meta), META)]
    story += _blocks(markdown, A4[0] - 2 * margin)
    decorate = lambda c, d: _decorate(c, d, date_str)  # noqa: E731
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buf.getvalue()
