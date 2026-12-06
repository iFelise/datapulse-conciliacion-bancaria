import random
import time
from datetime import date, timedelta

import pytest

from app import matching
from app.matching import apply_decisions, group_id, reconcile
from app.reader import Entry

START = date(2026, 11, 1)


def rows(*items) -> list[Entry]:
    """(día, pesos, referencia, texto) -> movimientos con filas 2, 3, 4…"""
    return [
        Entry(n, START + timedelta(days=i[0] - 1), i[1] * 100, *(list(i[2:]) + ["", ""])[:2])
        for n, i in enumerate(items, start=2)
    ]


def only(outcome):
    assert len(outcome.groups) == 1, outcome
    return outcome.groups[0]


def test_reference_written_in_other_ways():
    for text in ("PAGO FV-1042", "PAGO FV 1042", "pago fv1042", "PSE 1042"):
        group = only(reconcile(rows((3, 500, "", text)), rows((2, 500, "FV-1042", "Ana")), 3))
        assert (group.status, group.confidence) == ("match", "alta"), text


@pytest.mark.parametrize(
    ("reference", "text"),
    [
        ("FE-2026-001", "PAGO FE-2026-001"), ("FE-2026-001", "PAGO FE2026/1"), ("2026-001", "PAGO 2026-001"),
        ("001-1042", "PAGO 001-1042"), ("001-1042", "PAGO 1042"), ("FV-1042", "PAGO FV-0001042"),
        ("FV-0001042", "PAGO FV-1042"), ("SETP 990000123", "PAGO SETP990000123"), ("0042", "FACTURA 0042"),
    ],
)  # fmt: skip
def test_common_invoice_formats(reference, text):
    # A 20 días de distancia, solo la referencia puede unirlos.
    assert only(reconcile(rows((21, 500, "", text)), rows((1, 500, reference)), 3)).status == "review"


def test_shortened_list_of_invoices():
    sales = rows((2, 100, "FV-1001"), (2, 250, "FV-1002"))
    group = only(reconcile(rows((3, 350, "", "PAGO FV-1001,1002")), sales, 3))
    assert (group.status, group.sales) == ("match", [0, 1])


def test_loose_number_does_not_override_a_full_reference():
    out = reconcile(rows((3, 500, "", "PAGO FV-1042")), rows((3, 700, "FV-1042"), (3, 500, "NC-1042")), 3)
    assert only(out).sales == [0]
    assert out.groups[0].status == "review"


def test_a_word_or_a_cash_register_is_not_a_reference():
    words = reconcile(rows((4, 500)), rows((4, 500, "Contado"), (9, 80, "Contado")), 3)
    assert words.only_sales[1].startswith("Ningún pago")
    assert not reconcile(rows((20, 500, "", "OFICINA 42")), rows((4, 500, "42")), 3).groups  # muy corto
    register = rows(*((4, n, "CAJA-1", "") for n in range(100, 130)))
    out = reconcile(rows((20, 100, "", "CAJA-1")), register, 3)
    assert not out.groups


def test_repeated_references_do_not_explode():
    bank = rows(*((4, n, "", "FV-1042") for n in range(1, 10_001)))
    sales = rows(*((4, n, "FV-1042", "") for n in range(1, 10_001)))
    started = time.perf_counter()
    check_nothing_lost(bank, sales, reconcile(bank, sales, 3))
    assert time.perf_counter() - started < 20


def test_reference_wins_over_a_closer_date():
    out = reconcile(rows((5, 500, "", "FV-2000")), rows((5, 500, "FV-1999"), (3, 500, "FV-2000")), 3)
    assert only(out).sales == [1]
    assert list(out.only_sales) == [0]


def test_reference_outside_tolerance_is_not_settled_silently():
    group = only(reconcile(rows((28, 500, "", "FV-1042")), rows((1, 500, "FV-1042")), 3))
    assert group.status == "review"
    assert "27 días" in group.reason


def test_one_payment_covers_several_invoices():
    sales = rows((1, 100, "FV-1001"), (2, 250, "FV-1002"), (3, 50, "FV-1003"))
    group = only(reconcile(rows((3, 400, "", "FV-1001 FV-1002 FV-1003")), sales, 3))
    assert (group.status, group.sales) == ("match", [0, 1, 2])
    late = only(reconcile(rows((20, 400, "", "FV-1001 FV-1002 FV-1003")), sales, 3))
    assert late.status == "review"


def test_loose_numbers_that_sum_count_as_references():
    sales = rows((1, 100, "1001"), (2, 250, "1002"))
    assert only(reconcile(rows((3, 350, "", "FACTURAS 1001 1002")), sales, 3)).status == "match"


def test_one_invoice_paid_in_parts():
    bank = rows((2, 300, "", "FV-1001"), (4, 700, "", "FV-1001"))
    group = only(reconcile(bank, rows((2, 1000, "FV-1001")), 3))
    assert (group.status, group.bank) == ("match", [0, 1])


@pytest.mark.parametrize(("paid", "words"), [(975, "2,5 %"), (400, "abono parcial"), (1200, "de más"), (900, "(10 %)")])
def test_same_reference_other_amount_goes_to_review(paid, words):
    group = only(reconcile(rows((2, paid, "", "FV-1001")), rows((2, 1000, "FV-1001")), 3))
    assert group.status == "review"
    assert words in group.reason


def test_loose_number_with_unrelated_amount_is_ignored():
    out = reconcile(rows((2, 80, "", "OFICINA 1001")), rows((2, 1000, "1001")), 3)
    assert not out.groups
    close = only(reconcile(rows((2, 975, "", "OFICINA 1001")), rows((2, 1000, "1001")), 3))
    assert close.status == "review"


def test_only_option_by_amount_and_date():
    group = only(reconcile(rows((4, 500)), rows((2, 500)), 3))
    assert (group.status, group.confidence) == ("match", "media")
    assert not reconcile(rows((9, 500)), rows((2, 500)), 3).groups


def test_ambiguous_amount_asks_for_review():
    two_sales = reconcile(rows((4, 500)), rows((4, 500, "A-1"), (4, 500, "A-2")), 3)
    assert only(two_sales).status == "review"
    assert "2 ventas" in two_sales.groups[0].reason
    two_payments = reconcile(rows((4, 500), (5, 500)), rows((4, 500, "A-1")), 3)
    assert only(two_payments).status == "review"
    assert "2 pagos" in two_payments.groups[0].reason


def test_customer_name_breaks_the_tie():
    sales = rows((4, 500, "A-1", "Julián Restrepo"), (4, 500, "A-2", "Marta Ospina"))
    group = only(reconcile(rows((4, 500, "", "TRANSF MARTA LUCIA OSPINA")), sales, 3))
    assert (group.status, group.sales) == ("match", [1])


def test_bank_mentions_a_different_invoice():
    bank = rows((4, 500, "", "FV-1001"), (4, 500, "", "FV-1001"))
    out = reconcile(bank, rows((4, 500, "FV-1001"), (4, 500, "FV-1002")), 3)
    assert [g.status for g in out.groups] == ["match", "review"]
    assert "menciona FV-1001" in out.groups[1].reason


def test_sum_without_reference():
    sales = rows((2, 100, "A-1", "Altos del Prado"), (3, 250, "A-2", "Altos del Prado"), (3, 33, "A-3", "Otro"))
    assert only(reconcile(rows((4, 350, "", "OFICINA")), sales, 3)).status == "review"
    assert only(reconcile(rows((4, 350, "", "ALTOS DEL PRADO")), sales, 3)).status == "match"
    # Sumar facturas de clientes distintos sería casualidad.
    assert not reconcile(rows((4, 133, "", "OFICINA")), sales, 3).groups
    no_names = rows((2, 100, "A-1"), (2, 100, "A-2"), (3, 250, "A-3"))
    assert "2 combinaciones" in only(reconcile(rows((4, 350)), no_names, 3)).reason


def test_leftovers_say_why():
    bank = rows((4, 500, "", "FV-1001"), (4, 500, "", "FV-1001"), (4, 70), (4, 80))
    sales = rows((4, 500, "FV-1001"), (20, 70, "FV-1002"), (4, 90, "FV-1003"))
    out = reconcile(bank, sales, 3)
    assert "pago repetido" in out.only_bank[1]
    assert "FV-1002" in out.only_bank[2] and "16 días" in out.only_bank[2]
    assert out.only_bank[3].startswith("Ninguna venta")
    assert "fila 4" in out.only_sales[1]
    assert out.only_sales[2].startswith("Ningún pago")
    twice = reconcile(rows((4, 500, "", "FV-1001")), rows((4, 500, "FV-1001"), (4, 500, "FV-1001")), 3)
    assert "repetida" in twice.only_sales[1]


def test_decisions():
    bank, sales = rows((4, 500), (9, 80)), rows((4, 500, "A-1"), (4, 500, "A-2"), (9, 80))
    out = reconcile(bank, sales, 3)
    review, match = (next(g for g in out.groups if g.status == s) for s in ("review", "match"))
    accepted = apply_decisions(out, bank, sales, {group_id(review, bank, sales), "no-existe"}, set())
    assert all(g.status == "match" for g in accepted.groups)
    rejected = apply_decisions(out, bank, sales, set(), {group_id(match, bank, sales)})
    assert rejected.only_bank[1] == "Separado a mano."
    assert len(out.groups) == 2  # el resultado original no cambia


def check_nothing_lost(bank, sales, out):
    used_bank = [i for g in out.groups for i in g.bank] + list(out.only_bank)
    used_sales = [i for g in out.groups for i in g.sales] + list(out.only_sales)
    assert sorted(used_bank) == list(range(len(bank)))
    assert sorted(used_sales) == list(range(len(sales)))
    for g in out.groups:
        if g.status == "match":
            assert sum(bank[i].cents for i in g.bank) == sum(sales[i].cents for i in g.sales)
    assert len({group_id(g, bank, sales) for g in out.groups}) == len(out.groups)


@pytest.mark.parametrize("seed", range(150))
def test_every_row_ends_in_one_place_and_matches_balance(seed):
    rng = random.Random(seed)
    names = ["Ana Pardo", "Luis Mora", "Taller Sur", ""]

    def make(count, bank):
        return rows(
            *(
                (
                    rng.randint(1, 12), rng.choice([10, 20, 30, 50, 60, 100]),
                    "" if bank else rng.choice([f"FV-{rng.randint(1000, 1012)}", str(rng.randint(1000, 1012)), ""]),
                    " ".join(f"FV-{rng.randint(1000, 1012)}" for _ in range(rng.randint(0, 3))) + " " + rng.choice(names)
                    if bank else rng.choice(names),
                )
                for _ in range(count)
            )
        )  # fmt: skip

    bank, sales = make(rng.randint(1, 30), True), make(rng.randint(1, 30), False)
    out = reconcile(bank, sales, rng.randint(0, 5))
    check_nothing_lost(bank, sales, out)


@pytest.mark.parametrize("amounts", [1, 40, 10**6])
def test_large_files_finish_quickly(amounts):
    rng = random.Random(7)
    bank = rows(*((rng.randint(1, 30), rng.randint(1, amounts), "", "ABONO QR") for _ in range(10_000)))
    sales = rows(
        *((rng.randint(1, 30), rng.randint(1, amounts), f"FV-{n}", f"Cliente {n % 50}") for n in range(10_000))
    )
    started = time.perf_counter()
    out = reconcile(bank, sales, 5)
    assert time.perf_counter() - started < 20
    check_nothing_lost(bank, sales, out)


def test_says_when_the_sum_search_was_cut(monkeypatch):
    monkeypatch.setattr(matching, "COMBO_BUDGET", 1)
    out = reconcile(rows((4, 999), (4, 998)), rows((4, 100), (4, 200), (4, 300)), 3)
    assert out.search_limited
    check_nothing_lost(rows((4, 999), (4, 998)), rows((4, 100), (4, 200), (4, 300)), out)


def test_repeated_payment_is_not_settled_with_other_invoices():
    text = "PAGO FV-1001 MARTA OSPINA"
    sales = [(5, 300, "FV-1001"), (5, 100, "FV-1002"), (5, 200, "FV-1003")]
    outcome = reconcile(rows((5, 300, "", text), (5, 300, "", text)), rows(*[(*s, "Marta Ospina") for s in sales]), 3)
    assert [g.status for g in outcome.groups] == ["match", "review"]
    assert "menciona FV-1001" in outcome.groups[1].reason
