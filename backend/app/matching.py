"""Motor de conciliación.

Va de la evidencia más fuerte a la más débil y nunca usa un movimiento dos veces:
  1. misma referencia y mismo valor
  2. referencias que suman: un pago de varias facturas, o una factura pagada por partes
  3. mismo valor y fecha cercana; si hay varias opciones posibles, pide revisión
  4. un pago que suma varias facturas del mismo cliente, sin referencia
Lo que la evidencia no sostiene queda «por revisar», nunca conciliado en silencio.
"""

import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations
from typing import Literal

from app.parsing import plain
from app.reader import Entry

MAX_COMBO = 4  # facturas por pago cuando no hay referencia que lo respalde
COMBO_POOL = 16  # facturas cercanas de un mismo cliente que se combinan
COMBO_BUDGET = 1_500_000  # sumas que se prueban, como máximo, en toda la conciliación
NEARBY = 600  # ventas cercanas que se miran por cada pago
CODE_PIECES = 5  # trozos de letras o números que puede tener una factura: FE-2026-001 tiene tres
MAX_REPEATS = 20  # ventas que pueden compartir un código antes de dejar de ser una referencia
CLOSE_AMOUNT = 0.15  # diferencia creíble para una retención o una comisión

# Palabras que no identifican a un cliente.
GENERIC = set(
    "sas ltda limitada compania empresa grupo comercial comercializadora servicios almacen tienda pago pagos "
    "transferencia consignacion abono cliente factura mostrador varios ventas para desde nequi daviplata "
    "banco cuenta ahorros corriente recaudo deposito".split()
)

Status = Literal["match", "review"]
Confidence = Literal["alta", "media", "baja"]


@dataclass
class Group:
    status: Status
    confidence: Confidence
    reason: str
    bank: list[int]
    sales: list[int]


@dataclass
class Outcome:
    groups: list[Group] = field(default_factory=list)
    only_bank: dict[int, str] = field(default_factory=dict)
    only_sales: dict[int, str] = field(default_factory=dict)
    search_limited: bool = False


def money(cents: int) -> str:
    whole, fraction = divmod(abs(cents), 100)
    return f"$ {whole:,}".replace(",", ".") + (f",{fraction:02d}" if fraction else "")


def days(count: int) -> str:
    return "misma fecha" if count == 0 else "1 día de diferencia" if count == 1 else f"{count} días de diferencia"


def group_id(group: Group, bank: list[Entry], sales: list[Entry]) -> str:
    """Se arma con las filas de los archivos: el mismo cruce siempre tiene el mismo identificador."""
    return f"b{'.'.join(str(bank[i].row) for i in group.bank)}-v{'.'.join(str(sales[i].row) for i in group.sales)}"


def _pieces(text: str) -> list[str]:
    """FE-2026/001 -> fe, 2026, 1. Los ceros a la izquierda cambian de un programa a otro."""
    found = re.findall(r"[a-z]+|[0-9]+", plain(text))
    return [(piece.lstrip("0") or "0") if piece.isdigit() else piece for piece in found]


class Matcher:
    def __init__(self, bank: list[Entry], sales: list[Entry], tolerance: int):
        self.bank, self.sales, self.tolerance = bank, sales, tolerance
        self.free_bank = set(range(len(bank)))
        self.free_sales = set(range(len(sales)))
        self.partner: dict[int, int] = {}  # venta -> movimiento del banco con el que se cruzó
        self.out = Outcome()

        self.names = [frozenset(re.findall(r"[a-z]{4,}", plain(s.text))) - GENERIC for s in sales]
        pieces = [_pieces(s.reference) for s in sales]
        codes = ["-".join(p) if any(x.isdigit() for x in p) else "" for p in pieces]
        # Lo que se repite en muchas ventas (una caja, un punto de venta) no identifica una factura.
        repeats = Counter(codes)
        self.codes = [code if repeats[code] <= MAX_REPEATS else "" for code in codes]

        # Referencia segura: el código completo (FV-1042). Referencia débil: solo su número (1042).
        by_code: dict[str, list[int]] = defaultdict(list)
        by_number: dict[str, list[int]] = defaultdict(list)
        for i, code in enumerate(self.codes):
            digits = sum(c.isdigit() for c in sales[i].reference)
            if not code:
                continue
            if not any(x.isalpha() for x in pieces[i]):
                if digits >= 4:
                    by_number[code].append(i)
            elif len(code.replace("-", "")) >= 3:
                by_code[code].append(i)
            if len(pieces[i][-1]) >= 4 and pieces[i][-1].isdigit() and pieces[i][-1] != code:
                by_number[pieces[i][-1]].append(i)
        by_number = {number: found for number, found in by_number.items() if len(found) <= MAX_REPEATS}

        self.words: list[set[str]] = []
        self.strong: list[list[int]] = []
        self.weak: list[list[int]] = []
        for entry in bank:
            words = _pieces(f"{entry.reference} {entry.text}")[:100]
            # «FV-1042», «FV 1042» y «fv1042» son los mismos trozos: se prueba cada tramo seguido.
            spans = ["-".join(words[i : i + size]) for size in range(1, CODE_PIECES + 1) for i in range(len(words))]
            strong = list(dict.fromkeys(i for span in spans for i in by_code.get(span, ())))
            weak = dict.fromkeys(i for span in spans for i in by_number.get(span, ()))
            self.words.append(set(words))
            self.strong.append(strong)
            self.weak.append([i for i in weak if i not in strong])

    def gap(self, b: int, s: int) -> int:
        return abs((self.bank[b].date - self.sales[s].date).days)

    def label(self, s: int) -> str:
        return self.sales[s].reference or f"la venta de la fila {self.sales[s].row}"

    def names_match(self, b: int, s: int) -> bool:
        name = self.names[s]
        return bool(name) and len(name & self.words[b]) >= min(2, len(name))

    def window(self, ordered: list[Entry], day: date) -> tuple[int, int]:
        margin = timedelta(days=self.tolerance)
        return (
            bisect_left(ordered, day - margin, key=lambda e: e.date),
            bisect_right(ordered, day + margin, key=lambda e: e.date),
        )

    def take(self, status: Status, confidence: Confidence, reason: str, bank: list[int], sales: list[int]) -> None:
        self.free_bank.difference_update(bank)
        self.free_sales.difference_update(sales)
        self.partner.update(dict.fromkeys(sales, bank[0]))
        self.out.groups.append(Group(status, confidence, reason, sorted(bank), sorted(sales)))

    def run(self) -> Outcome:
        self.same_reference_and_amount()
        self.linked_by_reference()
        self.same_amount()
        self.sums_without_reference()
        self.explain_leftovers()
        self.out.groups.sort(key=lambda g: (self.bank[g.bank[0]].date, g.bank[0]))
        return self.out

    # 1. Misma referencia y mismo valor ------------------------------------------

    def same_reference_and_amount(self) -> None:
        pairs = [
            (weak, self.gap(b, s), b, s)
            for b in range(len(self.bank))
            # El número suelto solo cuenta si el pago no menciona una factura completa.
            for weak, options in enumerate((self.strong[b], [] if self.strong[b] else self.weak[b]))
            for s in options
            if self.bank[b].cents == self.sales[s].cents
        ]
        for _, gap, b, s in sorted(pairs):
            if b not in self.free_bank or s not in self.free_sales:
                continue
            if gap <= self.tolerance:
                self.take("match", "alta", f"Misma referencia, mismo valor, {days(gap)}.", [b], [s])
            else:
                self.take("review", "media", f"Referencia y valor coinciden, pero hay {days(gap)}.", [b], [s])

    # 2. Referencias que suman ----------------------------------------------------

    def linked_by_reference(self) -> None:
        links = {b: sales for b in sorted(self.free_bank) if (sales := self._mentioned(b))}
        payments: dict[int, list[int]] = defaultdict(list)
        for b, sales in links.items():
            if len(sales) == 1:
                payments[sales[0]].append(b)
        # Primero los pagos de varias facturas; después, las facturas pagadas en una o varias partes.
        for b, sales in links.items():
            if len(sales) > 1 and self.free_sales.issuperset(sales):
                self._settle([b], sales)
        for s, bank in payments.items():
            if s in self.free_sales:
                self._settle(bank, [s])

    def _mentioned(self, b: int) -> list[int]:
        """Facturas libres que menciona un pago. Si una está repetida, cuenta la de fecha más cercana."""

        def unique(options: list[int]) -> list[int]:
            chosen: dict[str, int] = {}
            for s in sorted(options, key=lambda s: (self.gap(b, s), s)):
                if s in self.free_sales:
                    chosen.setdefault(self.codes[s], s)
            return list(chosen.values())

        strong, weak, paid = unique(self.strong[b]), unique(self.weak[b]), self.bank[b].cents
        # Un número suelto puede ser cualquier cosa: solo cuenta si el valor lo respalda.
        # «FV-1001, 1002» menciona dos facturas si entre las dos suman el pago.
        if weak and sum(self.sales[s].cents for s in strong + weak) == paid:
            return strong + weak
        if self.strong[b]:
            return strong
        close = [s for s in weak if abs(paid - self.sales[s].cents) <= CLOSE_AMOUNT * self.sales[s].cents]
        return close if len(close) == 1 else []

    def _settle(self, bank: list[int], sales: list[int]) -> None:
        received = sum(self.bank[b].cents for b in bank)
        billed = sum(self.sales[s].cents for s in sales)
        gap = max(self.gap(b, s) for b in bank for s in sales)
        who = "El pago menciona" if len(bank) == 1 else f"{len(bank)} pagos mencionan"
        what = self.label(sales[0]) if len(sales) == 1 else f"{len(sales)} facturas"
        if received == billed:
            if gap <= self.tolerance:
                self.take("match", "alta", f"{who} {what} y la suma es exacta.", bank, sales)
            else:
                reason = f"{who} {what} y la suma es exacta, pero hay hasta {days(gap)}."
                self.take("review", "media", reason, bank, sales)
            return
        difference = received - billed
        share = abs(difference) / billed
        if difference > 0:
            hint = f"pero entraron {money(difference)} de más."
        elif share <= CLOSE_AMOUNT:
            percent = f"{share * 100:.1f}".replace(".", ",").removesuffix(",0")
            hint = f"pero faltan {money(difference)} ({percent} %). Puede ser una retención o una comisión."
        else:
            hint = f"pero faltan {money(difference)}. Puede ser un abono parcial."
        self.take("review", "media" if share <= CLOSE_AMOUNT else "baja", f"{who} {what}, {hint}", bank, sales)

    # 3. Mismo valor y fecha cercana ------------------------------------------------

    def same_amount(self) -> None:
        bank_by: dict[int, list[int]] = defaultdict(list)
        sales_by: dict[int, list[int]] = defaultdict(list)
        for b in sorted(self.free_bank, key=lambda b: (self.bank[b].date, b)):
            bank_by[self.bank[b].cents].append(b)
        for s in sorted(self.free_sales, key=lambda s: (self.sales[s].date, s)):
            sales_by[self.sales[s].cents].append(s)
        for cents in sorted(bank_by.keys() & sales_by.keys()):
            self._pair_by_name(bank_by[cents], sales_by[cents])
            self._pair_by_date(
                [b for b in bank_by[cents] if b in self.free_bank],
                [s for s in sales_by[cents] if s in self.free_sales],
            )

    def _pair_by_name(self, bank: list[int], sales: list[int]) -> None:
        ordered = [self.sales[s] for s in sales]
        options: dict[int, list[int]] = {}
        wanted: dict[int, int] = defaultdict(int)
        for b in bank:
            low, high = self.window(ordered, self.bank[b].date)
            if high - low > NEARBY:
                continue  # demasiadas ventas iguales: que decida la fecha y lo revise una persona
            options[b] = [s for s in sales[low:high] if self.names_match(b, s)]
            for s in options[b]:
                wanted[s] += 1
        for b, found in options.items():
            if len(found) == 1 and wanted[found[0]] == 1 and self._mentions_other(b, found[0]) is None:
                reason = f"Mismo valor y el banco menciona al cliente, {days(self.gap(b, found[0]))}."
                self.take("match", "alta", reason, [b], found)

    def _mentions_other(self, b: int, s: int) -> int | None:
        return next((x for x in self.strong[b] if x != s), None)

    def _pair_by_date(self, bank: list[int], sales: list[int]) -> None:
        bank_entries, sales_entries = [self.bank[b] for b in bank], [self.sales[s] for s in sales]
        sales_near = {b: _span(self.window(sales_entries, self.bank[b].date)) for b in bank}
        bank_near = {s: _span(self.window(bank_entries, self.sales[s].date)) for s in sales}
        by_day: dict[date, list[int]] = defaultdict(list)
        for s in reversed(sales):
            by_day[self.sales[s].date].append(s)
        # Primero las parejas del mismo día, luego las de un día de diferencia, y así hasta la tolerancia.
        for gap in range(self.tolerance + 1):
            for b in bank:
                # Lo normal es que la venta sea anterior al pago: ese lado se prueba primero.
                for offset in (-gap, gap):
                    same_day = by_day.get(self.bank[b].date + timedelta(days=offset))
                    if b in self.free_bank and same_day:
                        s = same_day.pop()
                        self._judge_pair(b, s, gap, sales_near[b], bank_near[s])

    def _judge_pair(self, b: int, s: int, gap: int, sales_near: int, bank_near: int) -> None:
        base = f"Mismo valor, {days(gap)}"
        other = self._mentions_other(b, s)
        if other is not None:
            self.take("review", "baja", f"{base}, pero el banco menciona {self.label(other)}.", [b], [s])
        elif sales_near == 1 and bank_near == 1:
            self.take("match", "media", f"{base}. Es la única opción en esos días.", [b], [s])
        else:
            many = f"{sales_near} ventas" if sales_near > 1 else f"{bank_near} pagos"
            self.take("review", "baja", f"{base}, pero hay {many} por ese valor en esos días.", [b], [s])

    # 4. Sumas sin referencia --------------------------------------------------------

    def sums_without_reference(self) -> None:
        budget = COMBO_BUDGET
        ordered = sorted(self.free_sales, key=lambda s: (self.sales[s].date, s))
        entries = [self.sales[s] for s in ordered]
        for b in sorted(self.free_bank, key=lambda b: (self.bank[b].date, b)):
            target = self.bank[b].cents
            low, high = self.window(entries, self.bank[b].date)
            if high - low > NEARBY:
                self.out.search_limited = True
            # Un pago cubre facturas de un solo cliente: mezclar clientes daría sumas por casualidad.
            customers: dict[str, list[int]] = defaultdict(list)
            for s in ordered[low : min(high, low + NEARBY)]:
                if s in self.free_sales and self.sales[s].cents < target:
                    customers[plain(self.sales[s].text)].append(s)
            found: list[list[int]] = []
            for pool in customers.values():
                nearest = sorted(pool, key=lambda s: (self.gap(b, s), s))[:COMBO_POOL]
                for size in range(2, min(MAX_COMBO, len(nearest)) + 1):
                    for combo in combinations(nearest, size):
                        budget -= 1
                        if sum(self.sales[s].cents for s in combo) == target:
                            found.append(list(combo))
            if found:
                self._judge_sums(b, found)
            if budget <= 0:
                self.out.search_limited = True
                return

    def _judge_sums(self, b: int, found: list[list[int]]) -> None:
        named = [combo for combo in found if self.names_match(b, combo[0])]
        options = named or found
        combo = options[0]
        base = f"El pago es la suma exacta de {len(combo)} ventas"
        other = next((s for s in self.strong[b] if s not in combo), None)
        if other is not None:
            self.take("review", "baja", f"{base}, pero el banco menciona {self.label(other)}.", [b], combo)
        elif len(options) > 1:
            self.take("review", "baja", f"{base}, pero hay {len(options)} combinaciones posibles.", [b], combo)
        elif named:
            self.take("match", "media", f"{base} del cliente que menciona el banco.", [b], combo)
        else:
            same = " del mismo cliente" if self.sales[combo[0]].text else ""
            self.take("review", "baja", f"{base}{same}, sin una referencia que lo confirme.", [b], combo)

    # 5. Por qué quedó suelto lo que sobra ---------------------------------------------

    def explain_leftovers(self) -> None:
        bank_by: dict[int, list[int]] = defaultdict(list)
        sales_by: dict[int, list[int]] = defaultdict(list)
        for b in sorted(self.free_bank):
            bank_by[self.bank[b].cents].append(b)
        for s in sorted(self.free_sales):
            sales_by[self.sales[s].cents].append(s)
        repeated: dict[str, int] = {}  # referencia -> una venta con ese código que sí se cruzó
        for s in sorted(self.partner):
            repeated.setdefault(self.codes[s], s)

        for b in sorted(self.free_bank):
            used = next((s for s in self.strong[b] if s in self.partner), None)
            same = sales_by.get(self.bank[b].cents)
            if used is not None:
                row = self.bank[self.partner[used]].row
                reason = f"{self.label(used)} ya se cruzó con la fila {row} del banco. Puede ser un pago repetido."
            elif same:
                s = min(same[:NEARBY], key=lambda s: (self.gap(b, s), s))
                reason = f"Hay una venta por este valor ({self.label(s)}), pero con {days(self.gap(b, s))}."
            else:
                reason = "Ninguna venta sin cruzar tiene este valor."
            self.out.only_bank[b] = reason

        for s in sorted(self.free_sales):
            twin = repeated.get(self.codes[s]) if self.codes[s] else None
            same = bank_by.get(self.sales[s].cents)
            if twin is not None:
                reason = f"{self.label(s)} está repetida: la fila {self.sales[twin].row} de ventas ya se cruzó."
            elif same:
                b = min(same[:NEARBY], key=lambda b: (self.gap(b, s), b))
                reason = f"Hay un pago por este valor (fila {self.bank[b].row}), pero con {days(self.gap(b, s))}."
            else:
                reason = "Ningún pago sin cruzar tiene este valor."
            self.out.only_sales[s] = reason


def _span(window: tuple[int, int]) -> int:
    return window[1] - window[0]


def reconcile(bank: list[Entry], sales: list[Entry], tolerance: int) -> Outcome:
    return Matcher(bank, sales, tolerance).run()


def apply_decisions(
    outcome: Outcome, bank: list[Entry], sales: list[Entry], accepted: set[str], rejected: set[str]
) -> Outcome:
    """Aplica lo que decidió la persona: aceptar concilia el grupo; rechazar lo separa."""
    final = Outcome([], dict(outcome.only_bank), dict(outcome.only_sales), outcome.search_limited)
    for group in outcome.groups:
        key = group_id(group, bank, sales)
        if key in rejected:
            final.only_bank.update(dict.fromkeys(group.bank, "Separado a mano."))
            final.only_sales.update(dict.fromkeys(group.sales, "Separado a mano."))
        elif key in accepted and group.status == "review":
            reason = f"Confirmado a mano. {group.reason}"
            final.groups.append(Group("match", group.confidence, reason, group.bank, group.sales))
        else:
            final.groups.append(group)
    return final
