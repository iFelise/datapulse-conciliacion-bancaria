"""Genera los archivos de ejemplo (empresa, clientes y banco ficticios).

python -m app.sample ../frontend/public/ejemplo
"""

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook

CUSTOMERS = [
    "Construcciones Arrayán SAS", "Taller Moncada", "Edificio Los Guaduales", "Remodelaciones Quimbaya",
    "Marta Lucía Ospina", "Obras Tequendama SAS", "Carpintería El Roble", "Julián Restrepo",
    "Conjunto Altos del Prado", "Pinturas Zafiro", "Acabados Sinú", "Hernán Villamizar",
]  # fmt: skip


def build() -> tuple[list[list], list[list]]:
    rng = random.Random(1042)
    sales: list[list] = []
    bank: list[list] = []
    number = 1042

    def sale(day: int, customer: str, pesos: int) -> str:
        nonlocal number
        code = f"FV-{number}"
        number += 1
        sales.append([date(2026, 11, day), code, customer, pesos])
        return code

    def pay(day: int, reference: str, text: str, pesos: int) -> None:
        bank.append([date(2026, 11, day), reference, text, pesos])

    def unique() -> int:
        return rng.randrange(62, 1890) * 1000 + rng.choice([0, 500, 900])

    def short(customer: str) -> str:
        return customer.upper().replace(" SAS", "").translate(str.maketrans("ÁÉÍÓÚ", "AEIOU"))

    # Ventas comunes: unas llegan con referencia, otras con el nombre y otras solo con el valor.
    for index in range(54):
        day = 2 + index // 2
        customer, pesos = rng.choice(CUSTOMERS), unique()
        code = sale(day, customer, pesos)
        paid = min(day + rng.choice([0, 0, 1, 1, 2]), 30)
        channel = rng.choice(["PSE", "TRANSF", "QR"])
        kind = index % 3
        text = f"PAGO {channel} {code}" if kind == 0 else f"TRANSFERENCIA DE {short(customer)}"
        pay(paid, str(rng.randrange(10**7, 10**8)), text if kind < 2 else f"ABONO {channel}", pesos)

    # Un pago que cubre tres facturas.
    codes = [sale(d, "Obras Tequendama SAS", p) for d, p in ((9, 640000), (9, 318500), (10, 1204900))]
    pay(11, "77120418", "PAGO PROVEEDOR " + " ".join(codes), 640000 + 318500 + 1204900)
    # Dos ventas del mismo cliente en un pago sin referencia.
    sale(16, "Conjunto Altos del Prado", 455000)
    sale(17, "Conjunto Altos del Prado", 289900)
    pay(18, "80233117", "CONSIGNACION EN OFICINA", 744900)
    # Retención del 2,5 %.
    pay(13, "78100934", f"PAGO {sale(12, 'Construcciones Arrayán SAS', 2400000)}", 2340000)
    # Abono parcial.
    pay(20, "80911562", f"ABONO {sale(19, 'Remodelaciones Quimbaya', 1800000)}", 900000)
    # Dos ventas iguales el mismo día y un solo pago.
    sale(23, "Julián Restrepo", 150000)
    sale(23, "Marta Lucía Ospina", 150000)
    pay(24, "81500273", "ABONO QR", 150000)
    # Pago repetido.
    code = sale(24, "Taller Moncada", 386000)
    pay(25, "81620035", f"PAGO PSE {code}", 386000)
    pay(25, "81620036", f"PAGO PSE {code}", 386000)
    # Pago tardío con referencia.
    pay(27, "82004418", f"PAGO {sale(5, 'Edificio Los Guaduales', 972000)}", 972000)
    # Factura registrada dos veces.
    code = sale(26, "Pinturas Zafiro", 528400)
    sales.append([date(2026, 11, 26), code, "Pinturas Zafiro", 528400])
    pay(27, "82017765", f"TRANSF {code}", 528400)
    # Ventas que nunca llegaron al banco y entradas que nadie facturó.
    for day, customer, pesos in ((6, "Acabados Sinú", 1136000), (14, "Hernán Villamizar", 247300)):
        sale(day, customer, pesos)
    pay(10, "77098120", "CONSIGNACION CORRESPONSAL", 333000)
    pay(21, "81004877", "TRANSFERENCIA RECIBIDA", 95000)
    # Salidas del banco.
    for day, text, pesos in (
        (5, "PAGO PROVEEDOR FERROINSUMOS", -3850000), (15, "NOMINA QUINCENA", -4120000),
        (16, "GRAVAMEN 4X1000", -16480), (27, "PAGO ARRIENDO LOCAL", -2600000),
        (30, "CUOTA DE MANEJO", -14900), (30, "NOMINA QUINCENA", -4120000),
    ):  # fmt: skip
        pay(day, "", text, pesos)
    sales.append([date(2026, 11, 18), "NC-031", "Taller Moncada", -64000])

    bank.sort(key=lambda r: r[0])
    sales.sort(key=lambda r: (r[0], r[1]))
    return bank, sales


def write(folder: Path) -> None:
    bank, sales = build()
    folder.mkdir(parents=True, exist_ok=True)

    book = Workbook()
    page = book.active
    page.title = "Movimientos"
    for row in (
        ["Banco de Ejemplo"], ["Titular", "Ferretería La Escuadra"], ["Cuenta de ahorros", "000-000000-00"],
        ["Periodo", "01/11/2026 a 30/11/2026"], [],
        ["Fecha", "Referencia", "Descripción", "Débito", "Crédito", "Saldo"],
    ):  # fmt: skip
        page.append(row)
    balance = 12_480_300
    for day, reference, text, pesos in bank:
        balance += pesos
        page.append([day, reference, text, -pesos if pesos < 0 else None, pesos if pesos > 0 else None, balance])
        page.cell(page.max_row, 1).number_format = "dd/mm/yyyy"
        for column in (4, 5, 6):
            page.cell(page.max_row, column).number_format = "#,##0"
    for column, width in zip("ABCDEF", (14, 22, 48, 14, 14, 16), strict=True):
        page.column_dimensions[column].width = width
    book.save(folder / "extracto-noviembre.xlsx")

    with (folder / "ventas-noviembre.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Fecha", "Factura", "Cliente", "Fecha de vencimiento", "Total"])
        for day, code, customer, pesos in sales:
            due = day + timedelta(days=30)
            writer.writerow([f"{day:%d/%m/%Y}", code, customer, f"{due:%d/%m/%Y}", f"{pesos:,}".replace(",", ".")])


if __name__ == "__main__":
    write(Path(sys.argv[1]))
