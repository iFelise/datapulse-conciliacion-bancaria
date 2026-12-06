"""De un archivo Excel o CSV a movimientos: hoja, fila de títulos, columnas y valores."""

import csv
import io
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from itertools import count
from typing import Literal

import xlrd
from openpyxl import load_workbook
from openpyxl.reader.excel import ExcelReader
from openpyxl.utils import get_column_letter

from app.parsing import (
    Cell,
    ambiguous_thousands,
    cell_text,
    date_in_year,
    month_first,
    parse_date,
    parse_day,
    parse_direction,
    parse_money,
    plain,
    three_decimals,
)
from app.schemas import Mapping

Side = Literal["bank", "sales"]

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNZIPPED_BYTES = 40 * 1024 * 1024
MAX_TAGS = 2_000_000  # etiquetas XML: un Excel de 10.000 filas y 12 columnas tiene medio millón
MAX_WALKED_ROWS = 200_000  # filas de Excel que se recorren, aunque estén vacías
MAX_CELL = 32_767  # letras que admite una celda de Excel
MAX_ROWS = 10_000
MAX_COLUMNS = 60
MAX_GAP = 1000
HEADER_SEARCH_ROWS = 40
BLANK = ("", "-")  # varios bancos escriben un guion donde no hay valor
# Filas que parecen movimientos y no lo son. En ventas, «cancelada» no está: suele significar pagada.
NOT_A_MOVEMENT = "Saldo o total, no es un movimiento."
NOT_A_PAYMENT = dict.fromkeys(
    ["saldo inicial", "saldo anterior", "saldo final", "total", "totales", "initial_available_balance"],
    NOT_A_MOVEMENT,
)
NOT_A_SALE = {
    "anulada": "Factura anulada.",
    "anulado": "Factura anulada.",
    "nota credito": "Nota crédito.",
    "nota de credito": "Nota crédito.",
}


class ReadError(ValueError):
    """Problema del archivo que la persona puede corregir; el mensaje se muestra tal cual."""


@dataclass
class Table:
    sheets: list[str]
    sheet: str
    rows: list[list[Cell]]
    header_row: int  # número de fila del archivo; 0 = sin títulos

    @property
    def width(self) -> int:
        return max((len(row) for row in self.rows), default=0)

    @property
    def columns(self) -> list[str]:
        header = self.rows[self.header_row - 1] if self.header_row else []
        names = [cell_text(header[i]) if i < len(header) else "" for i in range(self.width)]
        return [name[:80] or f"Columna {get_column_letter(i + 1)}" for i, name in enumerate(names)]

    @property
    def body(self) -> list[tuple[int, list[Cell]]]:
        """Filas con datos, cada una con su número en el archivo original."""
        return [(n, row) for n, row in enumerate(self.rows, start=1) if n > self.header_row and row]


@dataclass
class Entry:
    row: int
    date: date
    cents: int
    reference: str
    text: str


@dataclass
class Skipped:
    side: Side
    row: int
    kind: Literal["outflow", "unreadable"]
    reason: str
    text: str
    cents: int | None


# --- Archivo -----------------------------------------------------------------


def read_table(content: bytes, sheet: str | None = None, header_row: int | None = None) -> Table:
    if len(content) > MAX_FILE_BYTES:
        raise ReadError("El archivo pesa más de 5 MB. Exporta un periodo más corto.")
    sheets: list[str] = []
    if content.startswith(b"PK\x03\x04"):
        sheets, sheet, rows = _read_excel(content, sheet)
    elif content.startswith(b"\xd0\xcf\x11\xe0"):
        sheets, sheet, rows = _read_old_excel(content, sheet)
    elif content.startswith(b"%PDF"):
        raise ReadError("Es un PDF. Descarga los movimientos del banco en Excel o CSV.")
    elif re.match(rb"\s*<", content.removeprefix(b"\xef\xbb\xbf")):  # varios bancos llaman .xls a una página web
        raise ReadError("No es un Excel sino una página web. Ábrelo en Excel y guárdalo como .xlsx.")
    else:
        sheet, rows = "", _read_csv(content)
    if not any(rows):
        raise ReadError("El archivo no tiene datos.")
    if header_row is None:
        header_row = find_header(rows)
    if header_row >= len(rows):
        raise ReadError(f"No hay datos debajo de la fila {header_row}. Corrige la fila de títulos.")
    return Table(sheets, sheet or "", rows, header_row)


def _read_excel(content: bytes, wanted: str | None) -> tuple[list[str], str, list[list[Cell]]]:
    try:
        _check_package(content)
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheets = [page.title for page in book.worksheets]
        if wanted and wanted not in sheets:
            raise ReadError(f"El archivo no tiene una hoja llamada «{wanted}».")
        walk = iter(range(MAX_WALKED_ROWS))
        for title in [wanted] if wanted else sheets:
            page = book[title]
            page.reset_dimensions()  # algunos bancos exportan mal el tamaño de la hoja
            rows = _limit(page.iter_rows(max_col=MAX_COLUMNS, values_only=True), walk)
            if any(rows):
                return sheets, title, rows
        return sheets, wanted or "", []
    except ReadError:
        raise
    except Exception as error:  # openpyxl lanza errores de muchos tipos ante archivos dañados
        raise ReadError(
            "No se pudo abrir el Excel. Ábrelo, guárdalo de nuevo como .xlsx e intenta otra vez."
        ) from error


def _read_old_excel(content: bytes, wanted: str | None) -> tuple[list[str], str, list[list[Cell]]]:
    try:
        book = xlrd.open_workbook(file_contents=content, logfile=io.StringIO(), on_demand=True, ragged_rows=True)
        sheets = book.sheet_names()
        if wanted and wanted not in sheets:
            raise ReadError(f"El archivo no tiene una hoja llamada «{wanted}».")
        walk = iter(range(MAX_WALKED_ROWS))
        for title in [wanted] if wanted else sheets:
            page = book.sheet_by_name(title)
            rows = _limit(([_old_cell(c, book.datemode) for c in row] for row in page.get_rows()), walk)
            if any(rows):
                return sheets, title, rows
        return sheets, "", []
    except ReadError:
        raise
    except Exception as error:  # también llega aquí un .xlsx con clave, que por fuera es igual a un .xls
        raise ReadError("El Excel está dañado o tiene clave. Ábrelo y guárdalo como .xlsx sin clave.") from error


def _old_cell(cell: xlrd.sheet.Cell, datemode: int) -> Cell:
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode)
    return cell.value if cell.ctype in (xlrd.XL_CELL_TEXT, xlrd.XL_CELL_NUMBER) else None


def _check_package(content: bytes) -> None:
    """Un Excel de pocos KB puede ocupar minutos de procesador: se mide antes de abrirlo."""
    too_big = ReadError("El Excel es demasiado grande al abrirlo. Exporta un periodo más corto.")
    with zipfile.ZipFile(io.BytesIO(content)) as package:
        if sum(item.file_size for item in package.infolist()) > MAX_UNZIPPED_BYTES:
            raise too_big
        if sum(package.read(item).count(b"<") for item in package.infolist()) > MAX_TAGS:
            raise too_big
    # Cientos de hojas pueden apuntar a la misma parte del archivo y hacer que se lea cientos de veces.
    book = ExcelReader(io.BytesIO(content), read_only=True)
    book.read_manifest()
    book.read_workbook()
    parts = [link.target for _, link in book.parser.find_sheets()]
    if len(set(parts)) < len(parts):
        raise ReadError("El Excel está dañado: tiene hojas repetidas. Guárdalo de nuevo e intenta otra vez.")


def _read_csv(content: bytes) -> list[list[Cell]]:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = content.decode("utf-16", errors="replace")
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise ReadError("El archivo no es un Excel ni un CSV.")
    lines = [line for line in text[:200_000].splitlines() if line.strip()][:200]
    # El separador es el que aparece en más líneas. La coma va de última: también separa decimales.
    delimiter = max("\t;|,", key=lambda d: sum(d in line for line in lines))
    try:
        return _limit(_records(text, delimiter), count())  # el peso del CSV ya acota sus filas
    except csv.Error as error:
        raise ReadError("El CSV tiene una celda dañada o demasiado larga.") from error


def _records(text: str, delimiter: str) -> Iterator[list[str]]:
    """Filas del CSV. Una comilla sin cerrar se traga las filas siguientes: se avisa en vez de perderlas."""
    broken = 0
    good = 0
    try:
        for _ in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True):
            good += 1
    except csv.Error:
        broken = good + 1
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    line = 0
    for number, record in enumerate(reader, start=1):
        if number == broken and reader.line_num > line + 1:
            raise ReadError(f"La fila {number} del CSV tiene una comilla sin cerrar. Corrígela y súbelo de nuevo.")
        # Dos comillas sueltas pueden formar una celda válida de varios renglones con otra fila adentro.
        if reader.line_num > line + 1 and any(_hides_a_row(cell, delimiter) for cell in record):
            raise ReadError(f"La fila {number} del CSV tiene comillas que unen varias filas. Corrígelas y súbelo.")
        line = reader.line_num
        yield record


def _hides_a_row(cell: str, delimiter: str) -> bool:
    return "\n" in cell and delimiter in cell and any(map(parse_date, re.split(rf"[{delimiter}\r\n]", cell)))


def _limit(source: Iterable, walk: Iterator[int]) -> list[list[Cell]]:
    """Recorta celdas y filas vacías del final, y corta los archivos demasiado largos."""
    rows: list[list[Cell]] = []
    filled = gap = 0
    for row in source:
        if next(walk, None) is None:
            raise ReadError("El archivo tiene demasiadas filas vacías. Bórralas y súbelo de nuevo.")
        cells = [None if isinstance(c, str) and not c.strip() else c for c in row[:MAX_COLUMNS]]
        while cells and cells[-1] is None:
            cells.pop()
        if not cells:
            gap += 1  # las filas vacías solo se guardan si después hay datos
            continue
        if any(isinstance(c, str) and len(c) > MAX_CELL for c in cells):
            raise ReadError("El archivo tiene una celda dañada o demasiado larga.")
        if gap > MAX_GAP:
            raise ReadError("Hay más de 1.000 filas vacías entre los datos. Bórralas y sube el archivo de nuevo.")
        rows.extend([] for _ in range(gap))
        rows.append(cells)
        gap = 0
        filled += 1
        if filled > MAX_ROWS + HEADER_SEARCH_ROWS:
            raise ReadError("El archivo tiene más de 10.000 filas. Divide el periodo.")
    return rows


# --- Columnas ----------------------------------------------------------------

# Cómo suelen titularse las columnas, de la pista más segura a la menos, y qué las descarta.
WORDS: dict[str, tuple[list[str], str]] = {
    "date": (
        [r"^fecha$", r"^fecha.*(movimiento|transaccion|venta|factura|emision)", r"fecha", r"date", r"^dia$"],
        r"venc|due",
    ),
    "credit": (
        [r"credito|abono|consignacion|entrada|ingreso|credit|deposit"],
        r"nota|tarjeta|saldo|fecha",
    ),
    "debit": (
        [r"debito|cargo|retiro|salida|egreso|debit|withdraw"],
        r"nota|tarjeta|saldo|fecha",
    ),
    "amount": (
        [
            r"^(valor|monto|importe|total|amount)$",
            r"(valor|monto|importe|neto) total|^total",
            r"valor|monto|importe",
            r"amount|total",
        ],
        r"saldo|iva|impuesto|sub|unit|descuento|retenc|balance|tax|fecha",
    ),
    "direction": (
        [r"naturaleza|signo|^(d/c|c/d|db/cr|cr/db)$", r"tipo|movimiento|transaccion|operacion"],
        r"fecha|valor|saldo",
    ),
    "reference": (
        [
            r"referencia|^ref|reference",
            r"factura|invoice",
            r"comprobante|documento|^(numero|no\.?|nro\.?|consecutivo)$",
        ],
        r"fecha|nit|cliente|valor|total|tipo|date",
    ),
    "bank_text": ([r"descripcion|description", r"concepto|detalle", r"transaccion|movimiento"], r"fecha|valor|tipo"),
    "sales_text": (
        [r"cliente|customer", r"tercero|razon social|comprador", r"nombre", r"descripcion|concepto"],
        r"nit|fecha|codigo|valor",
    ),
}


def _rank(role: str, name: Cell) -> int:
    """0 si el título no corresponde; mientras más alto, más segura la pista."""
    clues, excluded = WORDS[role]
    text = plain(cell_text(name))
    if not text or len(text) > 60 or re.search(excluded, text):
        return 0
    return next((10 - i for i, clue in enumerate(clues) if re.search(clue, text)), 0)


def find_header(rows: list[list[Cell]]) -> int:
    """Los bancos ponen titular, cuenta y periodo antes de la tabla: se busca la fila que parece de títulos."""
    best, best_score = 0, 1
    for number, row in enumerate(rows[:HEADER_SEARCH_ROWS], start=1):
        if len(row) < 2 or _looks_like_data(row):
            continue
        named = {i for i, cell in enumerate(row) if isinstance(cell, str) and any(_rank(role, cell) for role in WORDS)}
        if len(named) > best_score:
            best, best_score = number, len(named)
    if best:
        return best
    for number, row in enumerate(rows[:HEADER_SEARCH_ROWS], start=1):
        if sum(c is not None for c in row) > 1:
            return 0 if _looks_like_data(row) else number
    return 0


def _looks_like_data(row: list[Cell]) -> bool:
    dates = [c for c in row if parse_date(c) or parse_date(c, mdy=True)]
    return bool(dates) and any(parse_money(c) is not None for c in row if c not in dates)


def suggest_mapping(table: Table, side: Side) -> Mapping:
    sample = [row for _, row in table.body[:200]]
    columns = table.columns
    used: set[int | None] = set()

    def is_date(value: Cell) -> object:
        return parse_date(value) or parse_date(value, mdy=True)

    def is_day(value: Cell) -> object:
        return parse_day(value) or parse_day(value, mdy=True)

    def readable(index: int, parser: Callable[[Cell], object], minimum: float = 0.6) -> bool:
        values = [row[index] for row in sample if index < len(row) and cell_text(row[index]) not in BLANK]
        return bool(values) and sum(parser(v) is not None for v in values) / len(values) >= minimum

    def pick(role: str, parser: Callable[[Cell], object] | None = None) -> int | None:
        ranked = sorted((-_rank(role, name), i) for i, name in enumerate(columns) if i not in used)
        for rank, index in ranked:
            if rank and (parser is None or readable(index, parser)):
                used.add(index)
                return index
        return None

    def only_option(parser: Callable[[Cell], object]) -> int | None:
        """Sin un título reconocible, solo se propone una columna si es la única posible."""
        options = [i for i in range(table.width) if i not in used and readable(i, parser, 0.8)]
        found = options[0] if len(options) == 1 else None
        used.add(found)
        return found

    day = pick("date", is_date)
    if day is None:
        day = only_option(is_date)
    if day is None:  # sin año, 3.11 también podría ser un valor: hace falta el título
        day = pick("date", is_day)
    credit = debit = amount = None
    if side == "bank":
        credit = pick("credit", parse_money)
        debit = pick("debit", parse_money) if credit is not None else None
    if credit is None:
        amount = pick("amount", parse_money)
        if amount is None:
            amount = only_option(parse_money)
    direction = None
    if side == "bank" and amount is not None:
        # Aquí mandan los datos: la columna solo sirve si dice entrada o salida en casi todas las filas.
        options = [i for i in range(table.width) if i not in (day, amount) and readable(i, parse_direction, 0.9)]
        direction = max(options, key=lambda i: _rank("direction", columns[i]), default=None)
        used.add(direction)
    return Mapping(
        sheet=table.sheet or None,
        header_row=table.header_row,
        date=day,
        amount=amount,
        credit=credit,
        debit=debit,
        direction=direction,
        year=_guess_year(table),
        reference=pick("reference"),
        text=pick(f"{side}_text"),
    )


def _guess_year(table: Table) -> int | None:
    """El año del periodo que el banco escribe encima de la tabla."""
    above = " ".join(cell_text(c) for row in table.rows[: max(table.header_row - 1, 0)] for c in row)
    return max(map(int, re.findall(r"(?<!\d)20\d\d(?!\d)", above)), default=None)


def column_doubts(table: Table) -> tuple[list[int], dict[int, str]]:
    """Columnas con fechas sin año, y columnas donde 420.000 puede ser miles o decimales (con un ejemplo)."""
    columns = [[row[i] for _, row in table.body if i < len(row)] for i in range(table.width)]
    short = [i for i, cells in enumerate(columns) if _without_year(cells[:200])]
    examples = {i: example for i, cells in enumerate(columns) if (example := ambiguous_thousands(cells))}
    return short, examples


def _without_year(cells: list[Cell]) -> bool:
    """La mayoría manda: una celda rara no convierte la columna en fechas sin año."""
    short = sum(bool(parse_day(c) or parse_day(c, mdy=True)) for c in cells)
    return short > sum(bool(parse_date(c) or parse_date(c, mdy=True)) for c in cells)


# --- Movimientos -------------------------------------------------------------


def extract(table: Table, mapping: Mapping, side: Side) -> tuple[list[Entry], list[Skipped]]:
    """Cada fila con datos termina en una de las dos listas: ninguna se pierde."""
    name = "extracto del banco" if side == "bank" else "archivo de ventas"
    if mapping.date is None or (mapping.amount is None and mapping.credit is None):
        raise ReadError(f"Elige las columnas de fecha y valor en el {name}.")
    roles = ("date", "amount", "credit", "debit", "direction", "reference", "text")
    chosen = [getattr(mapping, role) for role in roles]
    if any(c is not None and c >= table.width for c in chosen):
        raise ReadError(f"Una de las columnas elegidas no existe en el {name}.")

    body = table.body
    days = [_at(row, mapping.date) for _, row in body]
    mdy = month_first(days)
    months = {found[0] for value in days if (found := parse_day(value, mdy))}
    if mapping.year is None and _without_year(days):
        raise ReadError(f"Las fechas del {name} no tienen año. Escríbelo junto a las columnas.")
    values = (mapping.amount, mapping.credit, mapping.debit)
    decimal = mapping.decimal or three_decimals(_at(row, index) for _, row in body for index in values)
    entries: list[Entry] = []
    skipped: list[Skipped] = []
    for number, row in body:
        day = parse_date(_at(row, mapping.date), mdy)
        if day is None and mapping.year and (found := parse_day(_at(row, mapping.date), mdy)):
            day = date_in_year(found, mapping.year, months)
        cents = _amount(row, mapping, decimal)
        unclear = False
        if side == "bank" and mapping.amount is not None and mapping.direction is not None and cents:
            way = parse_direction(_at(row, mapping.direction))
            unclear = way is None
            cents = -abs(cents) if way == -1 else cents
        void = _void(row, NOT_A_SALE if side == "sales" else NOT_A_PAYMENT)
        if table.header_row and row == table.rows[table.header_row - 1]:
            void = "Títulos repetidos."
        reference, text = cell_text(_at(row, mapping.reference))[:200], cell_text(_at(row, mapping.text))[:300]
        if day and cents and cents > 0 and not unclear and not void:
            entries.append(Entry(number, day, cents, reference, text))
            continue
        if void:
            kind, reason = "outflow", void
        elif day is None or cents is None:
            kind = "unreadable"
            both = day is None and cents is None
            what = "la fecha ni el valor" if both else "la fecha" if day is None else "el valor"
            reason = f"No se pudo leer {what}."
        elif unclear:
            kind, reason = "unreadable", "No se sabe si el dinero entró o salió."
        else:
            kind = "outflow"
            negative = "Salida de dinero." if side == "bank" else "Nota crédito o valor negativo."
            reason = negative if cents else "Valor en cero."
        label = " ".join(filter(None, (reference, text))) or " ".join(filter(None, map(cell_text, row)))
        skipped.append(Skipped(side, number, kind, reason, label[:300], cents))
    return entries, skipped


def _at(row: list[Cell], index: int | None) -> Cell:
    return row[index] if index is not None and index < len(row) else None


def _void(row: list[Cell], reasons: dict[str, str]) -> str:
    texts = (plain(c) for c in row if isinstance(c, str) and len(c) < 30)
    return next((reasons[text] for text in texts if text in reasons), "")


def _amount(row: list[Cell], mapping: Mapping, decimal: str) -> int | None:
    if mapping.amount is not None:
        return parse_money(_at(row, mapping.amount), decimal)
    total, found = 0, False
    for index, sign in ((mapping.credit, 1), (mapping.debit, -1)):
        cell = _at(row, index)
        if cell_text(cell) in BLANK:
            continue
        cents = parse_money(cell, decimal)
        if cents is None:  # un texto ilegible invalida la fila; una celda vacía no
            return None
        found = True
        total += cents if sign > 0 else -abs(cents)
    return total if found else None
