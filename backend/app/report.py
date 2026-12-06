"""Excel para el contador: un resumen que cuadra y una hoja por cada resultado."""

import io
from copy import copy
from datetime import date

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.matching import Group, Outcome
from app.reader import Entry, Skipped

# Los mismos colores de la pantalla: azul el banco, vino las ventas y oscuro lo que cuadra.
INK, MATCHED, BANK, SALES, PAPER, RULE = "1A2238", "2C355A", "2B548C", "8F2F4C", "EEF0F6", "CDD2DF"
MONEY = '"$" #,##0.00;[Red]-"$" #,##0.00'
DAY = "dd/mm/yyyy"
LINE = Border(bottom=Side(style="thin", color=RULE))

# Columnas de las hojas con cruces: título y ancho.
PAIR_COLUMNS = [
    ("Cruce", 8), ("Fecha banco", 13), ("Referencia banco", 20), ("Descripción banco", 38), ("Valor banco", 18),
    ("Fecha venta", 13), ("Factura", 16), ("Cliente", 32), ("Valor venta", 18), ("Diferencia", 16),
    ("Motivo", 60), ("Confianza", 12), ("Fila banco", 11), ("Fila ventas", 11),
]  # fmt: skip


def build_report(outcome: Outcome, bank: list[Entry], sales: list[Entry], skipped: list[Skipped]) -> bytes:
    book = Workbook()
    matched = [g for g in outcome.groups if g.status == "match"]
    review = [g for g in outcome.groups if g.status == "review"]
    _summary(book.active, outcome, matched, review, bank, sales, skipped)
    _pairs(book, "Conciliado", MATCHED, matched, bank, sales)
    _pairs(book, "Por revisar", INK, review, bank, sales)
    _loose(book, "Falta en ventas", BANK, "Referencia", "Descripción", outcome.only_bank, bank)
    _loose(book, "Falta en el banco", SALES, "Factura", "Cliente", outcome.only_sales, sales)

    columns = [("Archivo", 12), ("Fila", 8), ("Contenido", 60), ("Valor", 18), ("Motivo", 50)]
    rows = [["Banco" if s.side == "bank" else "Ventas", s.row, s.text, _pesos(s.cents), s.reason] for s in skipped]
    _sheet(book, "Fuera del cruce", INK, columns, rows, money=(4,))

    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def _summary(page, outcome: Outcome, matched, review, bank, sales, skipped) -> None:
    def line(name: str, b: list[int], s: list[int]) -> list:
        return [name, len(b), _pesos(sum(b)), len(s), _pesos(sum(s))]

    def of(groups: list[Group]) -> tuple[list[int], list[int]]:
        return [bank[i].cents for g in groups for i in g.bank], [sales[i].cents for g in groups for i in g.sales]

    page.title = "Resumen"
    _put(page, 1, 1, "Conciliación bancaria")
    page["A1"].font = Font(bold=True, size=16, color=INK)
    dates = [e.date for e in bank + sales]
    _put(page, 2, 1, f"Movimientos del {min(dates):%d/%m/%Y} al {max(dates):%d/%m/%Y}")
    _header(page, 4, ["Resultado", "Pagos en el banco", "Valor en el banco", "Ventas", "Valor en ventas"], INK)
    lines = [
        line("Conciliado", *of(matched)),
        line("Por revisar", *of(review)),
        line("Falta en ventas", [bank[i].cents for i in outcome.only_bank], []),
        line("Falta en el banco", [], [sales[i].cents for i in outcome.only_sales]),
        line("Total", [e.cents for e in bank], [e.cents for e in sales]),
    ]
    for row, values in enumerate(lines, start=5):
        _row(page, row, values, money=(3, 5))
    for cell in page[9]:
        cell.font = Font(bold=True, color=INK)
    outflows = sum(s.kind == "outflow" for s in skipped)
    _put(page, 11, 1, f"Filas fuera del cruce: {len(skipped)}. Están en la última hoja.")
    _put(page, 12, 1, f"Salidas, notas crédito o valores en cero: {outflows}")
    _put(page, 13, 1, f"No se pudieron leer: {len(skipped) - outflows}")
    _widths(page, [24, 19, 20, 12, 20])


def _pairs(book: Workbook, title: str, color: str, groups: list[Group], bank: list[Entry], sales: list[Entry]) -> None:
    rows = []
    for number, group in enumerate(groups, start=1):
        difference = sum(bank[i].cents for i in group.bank) - sum(sales[i].cents for i in group.sales)
        # Un cruce de varias facturas ocupa varias filas, pero cada valor aparece una sola vez.
        for k in range(max(len(group.bank), len(group.sales))):
            b = bank[group.bank[k]] if k < len(group.bank) else None
            s = sales[group.sales[k]] if k < len(group.sales) else None
            rows.append([
                number,
                *([b.date, b.reference, b.text, _pesos(b.cents)] if b else [None] * 4),
                *([s.date, s.reference, s.text, _pesos(s.cents)] if s else [None] * 4),
                *([_pesos(difference), group.reason, group.confidence.capitalize()] if k == 0 else [None] * 3),
                b.row if b else None,
                s.row if s else None,
            ])  # fmt: skip
    _sheet(book, title, color, PAIR_COLUMNS, rows, money=(5, 9, 10))


def _loose(
    book: Workbook, title: str, color: str, reference: str, text: str, loose: dict[int, str], entries: list[Entry]
) -> None:
    columns = [("Fecha", 13), (reference, 20), (text, 40), ("Valor", 18), ("Motivo", 64), ("Fila del archivo", 16)]
    ordered = sorted(loose, key=lambda i: (entries[i].date, entries[i].row))
    rows = [
        [e.date, e.reference, e.text, _pesos(e.cents), loose[i], e.row] for i, e in ((i, entries[i]) for i in ordered)
    ]
    _sheet(book, title, color, columns, rows, money=(4,))


def _pesos(cents: int | None) -> float | None:
    return None if cents is None else cents / 100


def _sheet(book: Workbook, title: str, color: str, columns: list[tuple[str, int]], rows: list[list], money) -> None:
    page = book.create_sheet(title)
    page.sheet_properties.tabColor = color
    _header(page, 1, [name for name, _ in columns], color)
    _widths(page, [width for _, width in columns])
    page.freeze_panes = "A2"
    page.page_setup.orientation = "landscape"
    page.page_setup.fitToHeight = 0
    page.sheet_properties.pageSetUpPr.fitToPage = True
    page.print_title_rows = "1:1"
    styles: dict = {}
    for number, values in enumerate(rows, start=2):
        _row(page, number, values, money, styles)
    if rows:
        page.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(rows) + 1}"
    else:
        _put(page, 2, 1, "Nada en esta hoja.")


def _put(page, row: int, column: int, value) -> None:
    cell = page.cell(row, column)
    _write(cell, value)
    cell.font = Font(color=INK)


def _write(cell, value) -> None:
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell.data_type = "s"  # un texto que empiece por «=» se guarda como texto, jamás como fórmula
    else:
        cell.value = value


def _row(page, row: int, values: list, money: tuple[int, ...], styles: dict | None = None) -> None:
    """`styles` recuerda el formato ya armado de cada tipo de celda: en 10.000 filas ahorra casi todo el tiempo."""
    styles = {} if styles is None else styles
    for column, value in enumerate(values, start=1):
        cell = page.cell(row, column)
        _write(cell, None if value == "" else value)
        kind = (
            "money"
            if column in money
            else "text"
            if isinstance(value, str)
            else "day"
            if isinstance(value, date)
            else ""
        )
        if kind in styles:
            cell._style = copy(styles[kind])
            continue
        cell.font = Font(color=INK)
        cell.border = LINE
        cell.alignment = Alignment(vertical="top", wrap_text=kind == "text")
        cell.number_format = {"money": MONEY, "day": DAY}.get(kind, "General")
        styles[kind] = copy(cell._style)


def _header(page, row: int, names: list[str], color: str) -> None:
    for column, name in enumerate(names, start=1):
        cell = page.cell(row, column, name)
        cell.font = Font(bold=True, color=color)
        cell.fill = PatternFill("solid", fgColor=PAPER)
        cell.border = Border(bottom=Side(style="medium", color=color))
        cell.alignment = Alignment(vertical="center", wrap_text=True)


def _widths(page, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        page.column_dimensions[get_column_letter(index)].width = width
