import asyncio
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import main, reader
from app.main import app
from app.sample import write

client = TestClient(app)

BANK = "Fecha;Descripción;Valor\n03/11/2026;PAGO FV-1001;500.000\n04/11/2026;ABONO;80.000\n05/11/2026;CUOTA;-9.000\n"
SALES = "Fecha;Factura;Cliente;Total\n02/11/2026;FV-1001;Ana;500.000\n04/11/2026;FV-1002;=1+1;70.000\nTotal;;;570.000\n"


def excel(*pages: tuple[str, list[list]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in pages:
        page = book.create_sheet(title)
        for row in rows:
            page.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def preview(content, side="bank", **data):
    content = content.encode() if isinstance(content, str) else content
    return client.post("/api/preview", files={"file": ("a.csv", content)}, data={"side": side, **data})


def send(path, bank=BANK, sales=SALES, **config):
    files = {name: c.encode() if isinstance(c, str) else c for name, c in (("bank", bank), ("sales", sales))}
    maps = {name: preview(content, name).json()["mapping"] for name, content in files.items()}
    return client.post(
        path,
        files={name: (f"{name}.csv", content) for name, content in files.items()},
        data={"config": json.dumps({**maps, **config})},
    )


def test_health_and_headers():
    response = client.get("/api/health")
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_preview_finds_the_table_under_the_bank_preamble():
    content = excel(
        ("Portada", []),
        ("Mov", [["Banco X"], ["Periodo", "01/11/2026 a 30/11/2026"], [],
                 ["Fecha", "Descripción", "Débito", "Crédito", "Saldo"], [date(2026, 11, 3), "PAGO", None, 500, 900]]),
    )  # fmt: skip
    body = preview(content).json()
    mapping = body["mapping"]
    assert (mapping["sheet"], mapping["header_row"], body["rows"]) == ("Mov", 4, 1)
    assert (mapping["date"], mapping["credit"], mapping["amount"]) == (0, 3, None)
    assert body["sample"] == [["2026-11-03", "PAGO", "", "500", "900"]]
    assert preview(content, sheet="Nada").status_code == 422
    assert preview(content, sheet="Portada").json()["detail"] == "El archivo no tiene datos."


def test_preview_ignores_due_dates_taxes_and_balances():
    text = "Fecha vencimiento,Subtotal,IVA,Fecha factura,Total,No.,NIT,Razón social\n" + (
        "2026-12-03,100,19,2026-11-03,119,55,900,Ana\n"
    )
    mapping = preview(text, "sales").json()["mapping"]
    assert [mapping[k] for k in ("date", "amount", "reference", "text")] == [3, 4, 5, 7]


def test_preview_without_titles():
    body = preview("03/11/2026|PAGO|500.000\n04/11/2026|PAGO|80.000").json()
    assert body["columns"] == ["Columna A", "Columna B", "Columna C"]
    assert (body["rows"], body["mapping"]["date"], body["mapping"]["amount"]) == (2, 0, 2)
    odd = preview("uno|dos\nx|y").json()
    assert (odd["columns"], odd["mapping"]["date"], odd["mapping"]["amount"]) == (["uno", "dos"], None, None)
    assert preview("solo\nuna").json()["mapping"]["header_row"] == 0


def test_preview_with_another_title_row():
    body = preview("a;b\nFecha;Valor\n03/11/2026;5", header_row=1).json()
    assert body["columns"] == ["a", "b"]
    assert "debajo de la fila 9" in preview("Fecha;Valor\n03/11/2026;5", header_row=9).json()["detail"]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_csv_encodings(encoding):
    assert preview(BANK.encode(encoding)).json()["columns"][1] == "Descripción"


@pytest.mark.parametrize(
    ("content", "words"),
    [
        (b"", "no tiene datos"), (b"%PDF-1.7", "PDF"), (b"\xd0\xcf\x11\xe0abc", ".xls"), (b"a\x00b", "no es un Excel"),
        (b"PK\x03\x04roto", "No se pudo abrir"), (b" \n ; \n", "no tiene datos"), (b"x" * 200_000, "celda"),
        (b"1;2\n" * 10_100, "10.000 filas"), (b"1" * (reader.MAX_FILE_BYTES + 1), "5 MB"),
    ],
)  # fmt: skip
def test_bad_files_explain_what_to_do(content, words):
    response = preview(content)
    assert response.status_code == 422
    assert words in response.json()["detail"]


def test_zip_bomb_is_rejected_before_opening():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("xl/worksheets/sheet1.xml", b"0" * (reader.MAX_UNZIPPED_BYTES + 1))
    assert "demasiado grande" in preview(out.getvalue()).json()["detail"]


def test_empty_rows():
    body = send("/api/reconcile", bank="Fecha;Valor\n\n\n03/11/2026;500.000\n" + "\n" * 3_000_000).json()
    assert body["bank"][0]["row"] == 4  # el número de fila sigue siendo el del archivo
    assert "filas vacías" in preview("Fecha;Valor\n03/11/2026;5\n" + "\n" * 1001 + "04/11/2026;5").json()["detail"]


def test_busy_server_says_so(monkeypatch):
    monkeypatch.setattr(main, "SLOTS", asyncio.Semaphore(0))
    monkeypatch.setattr(main, "WAIT_SECONDS", 0.01)
    response = preview(BANK)
    assert response.status_code == 503
    assert "Intenta de nuevo" in response.json()["detail"]


def test_body_limits():
    assert client.post("/api/preview", content=iter([b"x"])).status_code == 411
    assert client.post("/api/preview", headers={"content-length": "99999999"}, content=b"").status_code == 413
    assert client.post("/api/preview").status_code == 422


def test_reconcile_accounts_for_every_row():
    body = send("/api/reconcile").json()
    assert [g["id"] for g in body["groups"]] == ["b2-v2"]
    assert (len(body["only_bank"]), len(body["only_sales"])) == (1, 1)
    assert [(s["side"], s["row"], s["kind"]) for s in body["skipped"]] == [
        ("bank", 4, "outflow"),
        ("sales", 4, "unreadable"),
    ]


def test_credit_and_debit_columns():
    bank = (
        "Fecha;Detalle;Débito;Crédito\n03/11/2026;A;;500.000\n04/11/2026;B;9.000;\n05/11/2026;C;;\n"
        "06/11/2026;D;-;1.000\n07/11/2026;E;??;1.000\n08/11/2026;F;0;0\nxx;G;;?\n"
    )
    body = send("/api/reconcile", bank=bank).json()
    assert [e["cents"] for e in body["bank"]] == [50000000, 100000]
    reasons = [s["reason"] for s in body["skipped"] if s["side"] == "bank"]
    assert reasons[0] == "Salida de dinero." and reasons[3] == "Valor en cero."
    assert "la fecha ni el valor" in reasons[4]


def test_config_errors():
    assert "días de margen" in send("/api/reconcile", tolerance_days=99).json()["detail"]
    files = {"bank": ("b.csv", BANK.encode()), "sales": ("s.csv", SALES.encode())}
    for mapping, words in (({}, "Elige las columnas"), ({"date": 0, "amount": 40}, "no existe")):
        config = json.dumps({"bank": mapping, "sales": mapping})
        assert words in client.post("/api/reconcile", files=files, data={"config": config}).json()["detail"]
    outflows = "Fecha;Valor\n03/11/2026;-5\n"
    assert "entradas de dinero" in send("/api/reconcile", bank=outflows).json()["detail"]
    assert "ventas en el archivo" in send("/api/reconcile", sales=outflows).json()["detail"]


def test_report_balances_and_respects_decisions(tmp_path):
    write(tmp_path)
    bank, sales = ((tmp_path / n).read_bytes() for n in ("extracto-noviembre.xlsx", "ventas-noviembre.csv"))
    result = send("/api/reconcile", bank, sales).json()
    review = [g["id"] for g in result["groups"] if g["status"] == "review"]
    assert len(review) >= 4
    response = send("/api/report", bank, sales, accepted=review[:2], rejected=review[2:3])
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == [
        "Resumen", "Conciliado", "Por revisar", "Falta en ventas", "Falta en el banco", "Fuera del cruce"
    ]  # fmt: skip
    summary = [[c.value for c in row] for row in book["Resumen"]["A5:E9"]]
    for column in range(1, 5):
        assert sum(row[column] for row in summary[:4]) == pytest.approx(summary[4][column])
    assert summary[4][2] * 100 == sum(e["cents"] for e in result["bank"])
    numbers = {row[0].value for row in book["Por revisar"].iter_rows(min_row=2)}
    assert len(numbers) == len(review) - 3


def test_report_never_writes_formulas_from_the_files():
    book = load_workbook(io.BytesIO(send("/api/report").content))
    cell = book["Falta en el banco"]["C2"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")
    assert book["Por revisar"]["A2"].value == "Nada en esta hoja."


# --- Segunda auditoría ---------------------------------------------------------


def read(text: str, side="bank"):
    table = reader.read_table(text.encode())
    return reader.extract(table, reader.suggest_mapping(table, side), side)


def test_direction_column_separates_money_out():
    entries, skipped = read(
        "Fecha;Descripción;Tipo;Valor\n03/11/2026;PAGO;C;500.000\n04/11/2026;NOMINA;D;900.000\n"
        + "05/11/2026;ABONO;C;1.000\n" * 10
        + "06/11/2026;RARO;?;7.000\n07/11/2026;REVERSO;C;-5.000\n"
    )
    assert [e.cents for e in entries] == [50000000] + [100000] * 10
    assert [(s.kind, s.reason) for s in skipped] == [
        ("outflow", "Salida de dinero."),
        ("unreadable", "No se sabe si el dinero entró o salió."),
        ("outflow", "Salida de dinero."),
    ]


def test_void_invoices_and_credit_notes_are_not_sales():
    entries, skipped = read(
        "Fecha;Factura;Cliente;Estado;Total\n03/11/2026;FV-1;Ana;Anulada;5.000\n03/11/2026;FV-2;Ana;Cancelada;6.000\n"
        "03/11/2026;NC-1;Ana;Nota crédito;7.000\n",
        "sales",
    )
    assert [e.reference for e in entries] == ["FV-2"]
    assert [s.reason for s in skipped] == ["Factura anulada.", "Nota crédito."]


def test_three_decimal_column_is_read_the_same_in_every_row():
    entries, _ = read("Date,Description,Amount\n2026-11-03,PAY,1234.500\n2026-11-04,PAY,950.500\n")
    assert [e.cents for e in entries] == [123450, 95050]


def test_unclosed_quote_never_swallows_rows():
    start = "Fecha;Descripción;Valor\n03/11/2026;"
    lost = preview(start + 'A;5\n04/11/2026;"TUBO;6\n05/11/2026;B;7\n').json()["detail"]
    assert "fila 3" in lost and "comilla" in lost
    entries, _ = read(start + '"TUBO 1/2" PVC";5\n04/11/2026;"DOS\nRENGLONES";6\n')
    assert len(entries) == 2


def patched(content: bytes, part: str, change) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            data = old.read(item)
            new.writestr(item.filename, change(data) if item.filename == part else data)
    return out.getvalue()


SMALL = excel(("H", [["Fecha", "Valor"], [date(2026, 11, 3), 5]]))
SHEET = "xl/worksheets/sheet1.xml"


@pytest.mark.parametrize(
    ("part", "change", "words"),
    [
        (SHEET, lambda x: x.replace(b"</sheetData>", b'<row r="900000000"/></sheetData>'), "filas vacías"),
        (SHEET, lambda x: x.replace(b"</sheetData>", b"<row/>" * reader.MAX_TAGS + b"</sheetData>"), "demasiado grande"),
        (SHEET, lambda x: x.replace(b"Valor", b"a" * 40_000), "demasiado larga"),
        ("xl/workbook.xml", lambda x: x.replace(b"</sheets>", x[x.index(b"<sheet ") : x.index(b"</sheets>")] + b"</sheets>"), "hojas repetidas"),
    ],
)  # fmt: skip
def test_small_files_that_would_block_the_server(part, change, words):
    assert preview(SMALL).status_code == 200
    assert words in preview(patched(SMALL, part, change)).json()["detail"]


# --- Lo que antes quedaba como límite ------------------------------------------

SHORT = "Fecha;Descripción;Valor\n30/12;PAGO;500.000\n02/01;PAGO;80.000\n"


def test_year_comes_from_the_period_above_the_table():
    entries, _ = read("Banco;X\nPeriodo;15/12/2026 a 15/01/2027\n" + SHORT)
    assert [e.date for e in entries] == [date(2026, 12, 30), date(2027, 1, 2)]


def test_year_is_asked_for_when_the_file_does_not_say_it():
    body = preview(SHORT).json()
    assert (body["short_dates"], body["mapping"]["date"], body["mapping"]["year"]) == ([0], 0, None)
    assert "no tienen año" in send("/api/reconcile", bank=SHORT).json()["detail"]
    config = {"bank": {**body["mapping"], "year": 2027}, "sales": preview(SALES, "sales").json()["mapping"]}
    files = {"bank": ("b.csv", SHORT.encode()), "sales": ("v.csv", SALES.encode())}
    done = client.post("/api/reconcile", files=files, data={"config": json.dumps(config)}).json()
    assert [e["date"] for e in done["bank"]] == ["2026-12-30", "2027-01-02"]


def test_one_odd_date_does_not_ask_for_a_year():
    entries, skipped = read("Fecha;Descripción;Valor\n30/12/2026;A;5.000\n31/12/2026;B;5.000\n3/1;C;5.000\n")
    assert (len(entries), skipped[0].reason) == (2, "No se pudo leer la fecha.")


def test_person_can_say_they_are_decimals():
    content = "Date,Description,Amount\n2026-11-03,PAY,950.500\n2026-11-04,PAY,120.250\n"
    body = preview(content).json()
    assert body["thousands"] == {"2": "950.500"}
    table = reader.read_table(content.encode())
    mapping = reader.suggest_mapping(table, "bank")
    assert [e.cents for e in reader.extract(table, mapping, "bank")[0]] == [95050000, 12025000]
    mapping.decimal = "."
    assert [e.cents for e in reader.extract(table, mapping, "bank")[0]] == [95050, 12025]


def test_quotes_that_join_rows_are_reported():
    detail = preview('Fecha;Descripción;Valor\n03/11/2026;A;5\n04/11/2026;"TUBO;6\n05/11/2026;B";7\n').json()["detail"]
    assert "fila 3" in detail and "unen varias filas" in detail


def test_balances_and_repeated_titles_are_not_payments():
    entries, skipped = read(
        "Fecha;Descripción;Valor\n01/11/2026;Saldo inicial;900.000\n03/11/2026;PAGO;500.000\n"
        "Fecha;Descripción;Valor\n30/11/2026;TOTAL;1.400.000\n"
    )
    assert [e.row for e in entries] == [3]
    assert [s.reason for s in skipped] == [reader.NOT_A_MOVEMENT, "Títulos repetidos.", reader.NOT_A_MOVEMENT]


def test_old_excel():
    content = (Path(__file__).parent / "extracto.xls").read_bytes()
    body = preview(content).json()
    assert (body["sheets"], body["mapping"]["sheet"], body["rows"]) == (
        ["Portada", "Movimientos", "Vacía"],
        "Movimientos",
        2,
    )
    assert body["sample"][0] == ["2026-11-03", "PAGO FV-1001", "", "500000"]
    assert "llamada «X»" in preview(content, sheet="X").json()["detail"]
    assert "no tiene datos" in preview(content, sheet="Vacía").json()["detail"]
    assert "no tiene datos" in preview((Path(__file__).parent / "vacio.xls").read_bytes()).json()["detail"]
    assert "clave" in preview(content[:600]).json()["detail"]
    assert "página web" in preview("<html><table></table></html>").json()["detail"]
