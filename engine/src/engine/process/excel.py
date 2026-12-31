"""Excel de un proceso con la forma que usa el equipo: índice y todas las tablas, una bajo otra, en una sola hoja."""

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, GradientFill, PatternFill, Side
from openpyxl.utils import get_column_letter

HEAD, SOFT = GradientFill(stop=("F2F2F2", "B8CCE4"), degree=90), PatternFill("solid", fgColor="F2F2F2")
LINE = Border(bottom=Side("medium"))
BOLD, SMALL, LINK = Font(name="Calibri", size=12, bold=True), Font(name="Calibri", size=10), Font(name="Calibri", size=10, bold=True, color="0000FF")
FORMATS = {"share": '0"%"', "theme": '0"%"', "net": '0"%"', "mean": "0.0", "sd": "0.00"}
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _put(sheet, row: int, column: int, value: Any, font: Font = SMALL, **style: Any):
    cell = sheet.cell(row, column, value)
    if isinstance(value, str):
        cell.data_type = "s"  # un texto que empieza con «=» no es una fórmula
    cell.font = font
    for k, v in style.items():
        setattr(cell, k, v)
    return cell


def write(tables: list[dict[str, Any]], header: str, analyst: str, date: str) -> bytes:
    book = Workbook()
    index, sheet = book.active, book.create_sheet("Tables")
    index.title = "Table of Contents"
    index.column_dimensions["A"].width, index.column_dimensions["B"].width, index.column_dimensions["C"].width = 10, 110, 24
    big = Font(name="Calibri", size=14)
    _put(index, 1, 1, header, big)
    _put(index, 2, 1, date, big)
    _put(index, 4, 2, "Tablas", BOLD)
    _put(index, 4, 3, "Filtro", BOLD)
    sheet.column_dimensions["A"].width = 44
    for c in range(2, max(len(t["columns"]) for t in tables) + 2):
        sheet.column_dimensions[get_column_letter(c)].width = 12
    row = 1
    bold = Font(name="Calibri", size=11, bold=True)
    for i, t in enumerate(tables, 1):
        _put(index, 4 + i, 1, f"{i:04}", LINK).hyperlink = f"#Tables!A{row}"
        _put(index, 4 + i, 2, t["title"], Font(name="Calibri", size=11))
        _put(index, 4 + i, 3, t["name"], Font(name="Calibri", size=11))
        _put(sheet, row, 1, "Home", LINK).hyperlink = "#'Table of Contents'!A1"
        for text in (header, t["title"], *([f"Filtro: {t['name']}"] if t["name"] else []), f"Tabla: {i} de {len(tables)}"):
            row += 1
            _put(sheet, row, 1, text, BOLD)
        row += 1
        columns = t["columns"]
        sheet.row_dimensions[row].height, sheet.row_dimensions[row + 1].height = 33, 82
        for r, fill in ((row, HEAD), (row + 1, SOFT), (row + 2, SOFT)):
            _put(sheet, r, 1, None, bold, fill=fill)
        start = 0
        for c, column in enumerate(columns):
            _put(sheet, row, c + 2, column["group"] if c == start else None, bold, fill=HEAD, border=LINE, alignment=CENTER)
            _put(sheet, row + 1, c + 2, column["label"], bold, fill=SOFT, border=LINE, alignment=CENTER)
            _put(sheet, row + 2, c + 2, "%", bold, fill=SOFT, border=LINE, alignment=CENTER)
            if c + 1 == len(columns) or columns[c + 1]["group"] != column["group"]:
                if c > start:
                    sheet.merge_cells(start_row=row, end_row=row, start_column=start + 2, end_column=c + 2)
                start = c + 1
        row += 3
        lines = [(t["base_label"], "0", [c["n"] for c in columns])]
        if columns[0]["weighted"] is not None:
            lines = [(f"{t['base_label']} sin ponderar", "0", [c["n"] for c in columns]), (f"{t['base_label']} ponderada", "0", [c["weighted"] for c in columns])]
        lines += [("", "0", [])] + [(r["label"], FORMATS[r["kind"]], r["values"]) for r in t["rows"]]
        themes = {r["label"] for r in t["rows"] if r["kind"] == "theme"}
        for label, form, values in lines:
            font = Font(name="Calibri", size=10, bold=True) if label in themes else SMALL
            _put(sheet, row, 1, label or None, font, alignment=Alignment(wrap_text=True, vertical="center"))
            for c, v in enumerate(values):
                _put(sheet, row, c + 2, "-" if not v else v, font, number_format=form, alignment=Alignment(horizontal="center", vertical="center"))
            row += 1
        row += 2
        for text in ([f"Analista Responsable : {analyst}"] if analyst else []) + [f"Fecha : {date}"]:
            _put(sheet, row, 1, text, BOLD)
            row += 1
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def write_coded(sheets: list[tuple[str, list[str], list[list[Any]]]]) -> bytes:
    """Preguntas abiertas codificadas: una hoja por pregunta y una fila por encuesta que respondió."""
    book = Workbook()
    book.remove(book.active)
    for title, head, rows in sheets:
        sheet = book.create_sheet("".join("_" if c in "[]:*?/\\" else c for c in title)[:31])
        for c, text in enumerate(head, 1):
            _put(sheet, 1, c, text, Font(name="Calibri", size=11, bold=True), fill=SOFT, border=LINE)
            sheet.column_dimensions[get_column_letter(c)].width = 70 if text == "Respuesta" else 34 if text.startswith(("Código", "Tema")) else 14
        for r, values in enumerate(rows, 2):
            for c, v in enumerate(values, 1):
                _put(sheet, r, c, v, alignment=Alignment(wrap_text=True, vertical="top"))
        sheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
