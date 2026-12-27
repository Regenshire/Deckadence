"""Full-sheet PDF checklists for Collection Helper, independent of card slots."""
from functools import lru_cache
from io import BytesIO

from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError

from cutter_templates import CutterCanvas


MARGIN = 9 * mm
TITLES = {"checklist": "Collection Helper", "looking": "I am Looking For"}


def checklist_title(data):
    sheet = data.get("sheet", "checklist")
    if sheet not in ("checklist", "looking"):
        raise ValueError("Unknown checklist format.")
    return TITLES[sheet]


@lru_cache(maxsize=2)
def _font(loader, bold):
    """Use Deckadence's normal title-sheet fonts, embedded for portable text."""
    name = "ChecklistBold" if bold else "Checklist"
    path = getattr(loader(10, bold=bold), "path", None)
    if path:
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            return name
        except (TTFError, OSError):
            pass
    return "Helvetica-Bold" if bold else "Helvetica"


def _lines(text, font, size, width):
    """Keep long, unbroken set codes and card names inside their column."""
    for line in simpleSplit(text, font, size, width):
        if pdfmetrics.stringWidth(line, font, size) <= width:
            yield line
            continue
        part, used = "", 0
        for char in line:
            advance = pdfmetrics.stringWidth(char, font, size)
            if part and used + advance > width:
                yield part
                part, used = "", 0
            part += char
            used += advance
        if part:
            yield part


def build_checklist(data, services):
    """Draw the sorted result snapshot so prices and quantities match the screen."""
    rows = data.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Run Collection Helper to find cards to print.")
    title = checklist_title(data)
    looking = data.get("sheet") == "looking"
    # The shop sheet uses a smaller payload. Never render the private checklist
    # summary, price filters, binder name or copy target on this sheet.
    details = ("sets",) if looking else ("sets", "filters", "summary")
    if not all(isinstance(data.get(key), str) for key in details):
        raise ValueError("Missing checklist details.")

    # A card or label template must never shrink the checklist to a slot.
    width, height = A4 if data.get("paper") == "a4" else letter
    version = services["resolve_pdf_print_settings"]()["pdf_version"]
    output = BytesIO()
    pdf = CutterCanvas(output, pagesize=(width, height), pdfVersion=tuple(map(int, version.split("."))))
    pdf.setTitle(f"Deckadence — {title}")
    pdf.setAuthor("Deckadence")
    normal, bold = (_font(services["load_title_card_font"], weight) for weight in (False, True))
    left, right = MARGIN, width - MARGIN
    span = right - left
    bottom = MARGIN + 20
    # Anchors follow the checkbox, then reserve fixed-width numeric columns.
    headers = ("Set / #", "Card", "Rarity", "Finish")
    if looking:
        headers += ("Need",)
        starts = (left + 19, left + 97, right - 207, right - 143, right - 45)
    else:
        headers += ("Have", "Need", "Each")
        starts = (left + 19, left + 85, right - 269, right - 211, right - 123, right - 91, right - 58)
    ends = (*starts[1:], right)

    def line(y, shade):
        pdf.setStrokeGray(shade)
        pdf.setLineWidth(.55)
        pdf.line(left, y, right, y)

    def cell(i, text, y):
        if headers[i] in ("Have", "Need"):
            pdf.drawCentredString((starts[i] + ends[i]) / 2, y, text)
        elif headers[i] == "Each":
            pdf.drawRightString(right - 3, y, text)
        else:
            pdf.drawString(starts[i], y, text)

    def page_heading():
        top = height - MARGIN
        size = 16 if pdf.getPageNumber() == 1 else 11
        pdf.setFillGray(.08)
        pdf.setFont(bold, size)
        pdf.drawString(left, top - size, title)
        pdf.setFont(bold, 10)
        pdf.drawRightString(right, top - size, "Deckadence")
        line(top - size - 7, .17)
        line(bottom - 4, .68)
        pdf.setFillGray(.32)
        pdf.setFont(normal, 8)
        pdf.drawString(left, MARGIN + 2, "Deckadence  /  Missing cards")
        pdf.drawRightString(right, MARGIN + 2, f"Page {pdf.getPageNumber()}")
        return top - size - 14

    def table_heading(y):
        pdf.setFillGray(.92)
        pdf.rect(left, y - 19, span, 19, stroke=0, fill=1)
        pdf.setFillGray(.12)
        pdf.setFont(bold, 8.5)
        for i, label in enumerate(headers):
            cell(i, label, y - 12.5)
        line(y - 19, .57)
        return y - 19

    y = page_heading()
    for key in details:
        font, size = (bold, 10) if key == "sets" else (normal, 9)
        for text in _lines(data[key], font, size, span):
            if y < bottom + 15:
                pdf.showPage()
                y = page_heading()
            pdf.setFillGray(.12)
            pdf.setFont(font, size)
            pdf.drawString(left, y - size, text)
            y -= size + 2
        y -= 3
    if y < bottom + 45:
        pdf.showPage()
        y = page_heading()
    y = table_heading(y - 3)

    for row in rows:
        if not isinstance(row, list) or len(row) != len(headers) + 1 or not all(isinstance(value, str) for value in row):
            raise ValueError("Invalid checklist row.")
        number, name, alias, rarity, finish, *amounts = row
        cells = []
        for i, value in enumerate((number, name, rarity, finish, *amounts)):
            font = bold if headers[i] == "Need" else normal
            size = 9 if headers[i] in ("Card", "Need", "Each") else 8.5
            space = ends[i] - starts[i] - 6
            parts = [(font, size, text) for text in _lines(value, font, size, space)]
            if i == 1 and alias:
                parts.extend((normal, 8, text) for text in _lines(alias, normal, 8, space))
            cells.append(parts)
        row_height = 9 + 10.5 * max(1, max(map(len, cells)))
        if y - row_height < bottom:
            pdf.showPage()
            y = table_heading(page_heading())
        if y - row_height < bottom:
            raise ValueError("A checklist entry is too long to fit on a page.")
        center = y - row_height / 2
        pdf.setStrokeGray(.35)
        pdf.setLineWidth(.7)
        pdf.rect(left + 3, center - 4.25, 8.5, 8.5, stroke=1, fill=0)
        for i, parts in enumerate(cells):
            baseline = center + (len(parts) - 1) * 5.25 - 3
            for font, size, text in parts:
                pdf.setFont(font, size)
                pdf.setFillGray(.32 if size == 8 else .08)
                cell(i, text, baseline)
                baseline -= 10.5
        y -= row_height
        line(y, .81)

    pdf.save()
    output.seek(0)
    return output
