from datetime import date, datetime

import pytest

from app.parsing import (
    ambiguous_thousands,
    cell_text,
    date_in_year,
    month_first,
    parse_date,
    parse_day,
    parse_direction,
    parse_money,
    three_decimals,
)


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("420.000", 42000000), ("$ 1.234.567,89", 123456789), ("1,234,567.89", 123456789), ("1234567.5", 123456750),
        ("420,000", 42000000), ("0,500", 50), ("12,5", 1250), ("(50.000)", -5000000), ("50.000-", -5000000),
        ("-$ 50.000", -5000000), ("$ -50.000", -5000000), ("\u221250.000", -5000000), ("+80", 8000),
        ("COP 1.000", 100000), ("1.250\u00a0000", None), ("1 250 000,50", 125000050), ("$ 1 250", 125000), ("1250.000", 125000), ("1.234,", 123400),
        (420000, 42000000), (0.1 + 0.2, 30), (-15.5, -1550), (1e5, 10000000),
        ("500.000 CR", 50000000), ("900.000 DB", -90000000), ("COP 900.000db.", -90000000), ("0 DB", 0), ("-5 CR", -500), ("x CR", None),
        ("1" * 130_000 + "x", None),
        ("", None), ("abc", None), ("12/11/2026", None), ("1.2.3", None), ("1.23,456.7", None), ("--5", None),
        (None, None), (True, None), (float("nan"), None), (float("inf"), None), ("9" * 30, None), ("9" * 18, None), (date(2026, 1, 1), None),
    ],
)  # fmt: skip
def test_money(raw, cents):
    assert parse_money(raw) == cents


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("03/11/2026", date(2026, 11, 3)), ("3-11-26", date(2026, 11, 3)), ("2026-11-03", date(2026, 11, 3)),
        ("2026-11-03T08:30:00", date(2026, 11, 3)), ("20261103", date(2026, 11, 3)), (20261103, date(2026, 11, 3)),
        ("03/11/2026 08:30", date(2026, 11, 3)), ("3 de noviembre de 2026", date(2026, 11, 3)),
        ("03-Nov-2026", date(2026, 11, 3)), ("5 ago. 2026", date(2026, 8, 5)), ("12 sept 2026", date(2026, 9, 12)),
        (datetime(2026, 11, 3, 9), date(2026, 11, 3)), (date(2026, 11, 3), date(2026, 11, 3)),
        ("03-nov-2026 10:22", date(2026, 11, 3)), ("4 de noviembre de 2026, 8:00 a. m.", date(2026, 11, 4)),
        ("1" + " -" * 60_000, None), ("3/11", None), ("3 nov 26 X", None),
        ("31/02/2026", None), ("3 xyz 2026", None), ("Total", None), (None, None), (420000, None), ("01/01/1890", None),
    ],
)  # fmt: skip
def test_dates(raw, expected):
    assert parse_date(raw) == expected


def test_cell_text():
    assert cell_text(1042.0) == "1042"
    assert cell_text(datetime(2026, 11, 3, 9)) == "2026-11-03"


def test_month_first_needs_proof():
    assert month_first(["01/02/2026", "11/23/2026", None])
    assert not month_first(["01/02/2026", "03/04/2026"])
    assert not month_first(["23/11/2026", "11/23/2026"])
    assert parse_date("11/23/2026", mdy=True) == date(2026, 11, 23)


def test_direction_words():
    assert [parse_direction(v) for v in ("C", "Cr.", "Crédito", "+")] == [1] * 4
    assert [parse_direction(v) for v in ("D", "db", "DÉBITO", "-")] == [-1] * 4
    assert [parse_direction(v) for v in ("PSE", "", None, 7)] == [None] * 4


def test_three_decimals_need_proof():
    assert three_decimals(["950.500", "1234.500", None, 7, "", "80"]) == "."
    assert three_decimals(["950,500", "1234,500"]) == ","
    assert three_decimals(["0.500", "950.500"]) == "."
    assert three_decimals(["0.000", "950.500"]) == ""  # un cero con formato de miles no prueba nada
    assert three_decimals(["420.000", "950.500"]) == ""  # nada lo demuestra: son miles
    assert three_decimals(["1234.500", "1.234.567"]) == three_decimals(["1234.500", "12.5"]) == ""
    assert three_decimals(["1234.500", "420,000"]) == ""
    assert parse_money("950.500", ".") == 95050
    assert parse_money("950.500", ",") == 95050000


def test_ambiguous_thousands_gives_an_example():
    assert ambiguous_thousands([None, 5, "80", "$ 420.000", "950.500"]) == "420.000"
    assert ambiguous_thousands(["420.000", "1.234.567"]) == ambiguous_thousands(["420.000", "420,000"]) == ""
    assert ambiguous_thousands(["80", None]) == ""


def test_dates_without_a_year():
    assert [parse_day(v) for v in ("3/11", "03-nov", "3 de noviembre", "29/02")] == [(11, 3)] * 3 + [(2, 29)]
    assert parse_day("11/23", mdy=True) == (11, 23)
    assert [parse_day(v) for v in ("3/13", "30/02", "3 xyz", "Total", 3.11, None, "1" * 99)] == [None] * 7
    assert month_first(["1/2", "11/23"])
    assert date_in_year((11, 3), 2026, {11}) == date(2026, 11, 3)
    assert date_in_year((12, 30), 2027, {12, 1}) == date(2026, 12, 30)  # extracto de diciembre a enero
    assert date_in_year((1, 2), 2027, {12, 1}) == date(2027, 1, 2)
    assert date_in_year((12, 30), 2026, set(range(1, 13))) == date(2026, 12, 30)  # año completo
    assert date_in_year((2, 29), 2026, {2}) is None
