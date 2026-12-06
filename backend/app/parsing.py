"""Lectura de valores y fechas tal como los escriben los bancos y los programas de facturación."""

import re
import unicodedata
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

Cell = str | int | float | date | datetime | None

MAX_CENTS = 10**15  # diez billones de pesos; por encima es una cuenta, un NIT o un error

MAX_TEXT = 60  # ningún valor ni fecha ocupa más; revisar textos enormes bloquearía el servidor
MAX_CELL_TEXT = 1000  # letras de una celda que se usan

MONTH_NAMES = "ene jan,feb,mar,abr apr,may,jun,jul,ago aug,sep set,oct,nov,dic dec"
MONTHS = {name: number for number, names in enumerate(MONTH_NAMES.split(","), start=1) for name in names.split()}


def plain(value: object) -> str:
    """Minúsculas, sin tildes y con espacios sencillos, para comparar textos."""
    text = unicodedata.normalize("NFKD", "" if value is None else str(value))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).lower().split())


def cell_text(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # Excel guarda «1042» como 1042.0
    if isinstance(value, datetime):
        return value.date().isoformat()
    return " ".join(str(value)[:MAX_CELL_TEXT].split())


# Cómo escriben los bancos si el dinero entra o sale, en una columna aparte o pegado al valor (50.000 DB).
INFLOW = set("c cr cre cred credito creditos abono entrada ingreso deposito consignacion credit +".split())
OUTFLOW = set("d db dr deb debito debitos cargo salida egreso retiro debit -".split())


def parse_direction(value: Cell) -> int | None:
    """1 si el dinero entra, -1 si sale."""
    text = plain(cell_text(value)).strip(".")
    return 1 if text in INFLOW else -1 if text in OUTFLOW else None


def three_decimals(values: Iterable[Cell]) -> str:
    """Separador de una columna escrita con tres decimales (1234.500), o vacío si no los usa.

    Sin esto, 950.500 se leería como novecientos cincuenta mil en la misma columna.
    """
    proof = ""
    for value in values:
        text = re.sub(r"[^\d.,]", "", value) if isinstance(value, str) and len(value) <= MAX_TEXT else ""
        if not ("." in text or "," in text):
            continue
        if not (found := re.fullmatch(r"\d+([.,])\d{3}", text)) or (proof and found[1] != proof):
            return ""
        if re.match(r"\d{4}|0[.,](?!000)", text):
            proof = found[1]
    return proof


def ambiguous_thousands(values: Iterable[Cell]) -> str:
    """Un ejemplo si nada en la columna dice si 420.000 son miles o decimales; si no, vacío."""
    example = separator = ""
    for value in values:
        text = re.sub(r"[^\d.,]", "", value) if isinstance(value, str) and len(value) <= MAX_TEXT else ""
        if not ("." in text or "," in text):
            continue
        found = re.fullmatch(r"[1-9]\d{0,2}([.,])\d{3}", text)
        if not found or (separator and found[1] != separator):
            return ""
        example, separator = example or text, found[1]
    return example


def parse_money(value: Cell, decimal: str = "") -> int | None:
    """Devuelve centavos. Acepta 1.234.567,89 · 1,234,567.89 · $ 420.000 · (50.000) · 50.000- · 50.000 DB

    `decimal` es el separador que ya se sabe decimal: vea `three_decimals`.
    """
    negative = False
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    text = str(value)
    if isinstance(value, str):
        if len(value) > MAX_TEXT:
            return None
        text = re.sub(r"\$|COP", "", value.replace("−", "-"), flags=re.IGNORECASE).strip()
        if found := re.fullmatch(r"([^a-z]*\d[^a-z]*)(cr|db|dr)\.?\s*", text, flags=re.IGNORECASE):
            cents = parse_money(found[1], decimal)
            return -abs(cents) if cents and found[2].lower() != "cr" else cents
        # Los espacios solo valen como separador de miles completo: 1 250 000,50
        if re.search(r"\d\s+\d", text) and not re.fullmatch(r"\D*\d{1,3}(\s\d{3})+([.,]\d{1,2})?\D*", text):
            return None
        text = re.sub(r"\s", "", text)
        if text.startswith("(") and text.endswith(")"):
            negative, text = True, text[1:-1]
        elif found := re.fullmatch(r"([+-]?)([^+-]+)(-?)", text):
            negative, text = "-" in (found[1], found[3]), found[2]
        normalized = _normalize_separators(text, decimal)
        if normalized is None:
            return None
        text = normalized
    try:
        cents = int((Decimal(text) * 100).quantize(Decimal(1), rounding="ROUND_HALF_UP"))
    except (InvalidOperation, ValueError, OverflowError):
        return None
    if abs(cents) > MAX_CENTS:
        return None
    return -cents if negative else cents


def _normalize_separators(text: str, known: str) -> str | None:
    if not re.fullmatch(r"[.,]*[0-9][0-9.,]*", text):
        return None
    if "." in text and "," in text:
        decimal, thousands = (",", ".") if text.rfind(",") > text.rfind(".") else (".", ",")
        whole, _, fraction = text.rpartition(decimal)
        if not re.fullmatch(rf"\d{{1,3}}(\{thousands}\d{{3}})+", whole):
            return None
        return f"{whole.replace(thousands, '')}.{fraction or '0'}"
    separator = "," if "," in text else "."
    # Un grupo de tres cifras es separador de miles (420.000), salvo que empiece en cero (0,500).
    if separator != known and re.fullmatch(rf"[1-9]\d{{0,2}}(\{separator}\d{{3}})+", text):
        return text.replace(separator, "")
    if text.count(separator) > 1:
        return None
    return text.replace(separator, ".")


def month_first(values: Iterable[Cell]) -> bool:
    """¿La columna usa mes/día/año? Solo si alguna fecha lo demuestra y ninguna lo contradice."""
    evidence = False
    for value in values:
        if not isinstance(value, str):
            continue
        found = re.match(r"\s*(\d{1,2})[/.-](\d{1,2})(?:[/.-]\d{2,4})?(?![\d/.-])", value)
        if found:
            if int(found[1]) > 12:
                return False
            evidence = evidence or int(found[2]) > 12
    return evidence


def parse_date(value: Cell, mdy: bool = False) -> date | None:
    if isinstance(value, date):  # datetime también es date
        return _date(value.year, value.month, value.day)
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return None
    text = plain(cell_text(value))
    if found := re.fullmatch(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})([ t].*)?|(\d{4})(\d{2})(\d{2})", text):
        year, month, day = (found[1], found[2], found[3]) if found[1] else (found[5], found[6], found[7])
        return _date(int(year), int(month), int(day))
    if found := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})( .*)?", text):
        first, second = int(found[1]), int(found[2])
        day, month = (second, first) if mdy else (first, second)
        return _date(_year(found[3]), month, day)
    if found := re.fullmatch(
        r"(\d{1,2})[ /.-]+(?:de )?([a-z]{3})[a-z]*[ /.-]+(?:del? )?(\d{4}|\d{2})(,? \d{1,2}:.*)?", text
    ):
        return _date(_year(found[3]), MONTHS.get(found[2], 0), int(found[1]))
    return None


def parse_day(value: Cell, mdy: bool = False) -> tuple[int, int] | None:
    """(mes, día) de una fecha escrita sin año: 3/11, 03-nov, 3 de noviembre."""
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        return None
    text = plain(value)
    if found := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})", text):
        first, second = int(found[1]), int(found[2])
        month, day = (first, second) if mdy else (second, first)
    elif found := re.fullmatch(r"(\d{1,2})[ /.-]+(?:de )?([a-z]{3})[a-z]*\.?", text):
        month, day = MONTHS.get(found[2], 0), int(found[1])
    else:
        return None
    return (month, day) if _date(2000, month, day) else None  # 2000 es bisiesto: admite el 29 de febrero


def date_in_year(month_day: tuple[int, int], year: int, months: set[int]) -> date | None:
    """`year` es el del movimiento más reciente. Un extracto de diciembre a enero empieza el año anterior."""
    crosses = {12, 1} <= months and len(months) <= 6
    return _date(year - (crosses and month_day[0] > 6), *month_day)


def _year(text: str) -> int:
    return int(text) + (2000 if len(text) == 2 else 0)


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day) if 1990 <= year <= 2100 else None
    except ValueError:
        return None
