import { describe, expect, it } from "vitest";
import type { Entry, Result } from "./api";
import { buildLines, money, period, plural, search, shortDate, tally, type Decisions } from "./sheet";

const entry = (row: number, date: string, pesos: number, reference = "", text = ""): Entry => ({
  row,
  date,
  cents: pesos * 100,
  reference,
  text,
});

const result: Result = {
  bank: [entry(2, "2026-11-03", 500, "", "PAGO FV-1"), entry(3, "2026-11-04", 80), entry(4, "2026-11-02", 7)],
  sales: [entry(2, "2026-11-03", 500, "FV-1", "Julián Peña"), entry(3, "2026-11-04", 80, "FV-2"), entry(4, "2026-11-01", 1250000, "FV-3")],
  groups: [
    { id: "b2-v2", status: "match", confidence: "alta", reason: "r", bank: [0], sales: [0] },
    { id: "b3-v3", status: "review", confidence: "baja", reason: "r", bank: [1], sales: [1] },
  ],
  only_bank: [{ entry: 2, reason: "x" }],
  only_sales: [{ entry: 2, reason: "y" }],
  skipped: [],
  search_limited: false,
};

describe("hoja", () => {
  it("ordena por fecha y conserva todos los movimientos, decida lo que decida la persona", () => {
    const cases: Decisions[] = [{}, { "b3-v3": "accepted" }, { "b3-v3": "rejected", "b2-v2": "rejected" }];
    for (const decisions of cases) {
      const lines = buildLines(result, decisions);
      expect(lines.reduce((n, l) => n + l.bank.length + l.sales.length, 0)).toBe(6);
      expect(new Set(lines.map((l) => l.key)).size).toBe(lines.length);
    }
    expect(buildLines(result, {}).map((l) => l.state)).toEqual(["only_sales", "only_bank", "match", "review"]);
  });

  it("mueve los totales al aceptar o separar", () => {
    expect(tally(buildLines(result, {})).review).toEqual({ lines: 1, movements: 2, cents: 8000 });
    expect(tally(buildLines(result, { "b3-v3": "accepted" })).match.lines).toBe(2);
    const split = tally(buildLines(result, { "b3-v3": "rejected" }));
    expect([split.review.lines, split.only_bank.lines, split.only_sales.lines]).toEqual([0, 2, 2]);
  });

  it("busca sin tildes y por valor", () => {
    const lines = buildLines(result, {});
    expect(search(lines, "julian pena")).toHaveLength(1);
    expect(search(lines, "1.250.000")).toHaveLength(1);
    expect(search(lines, "1250000")).toHaveLength(1);
    expect(search(lines, "  ")).toHaveLength(4);
    expect(search(lines, "nadie")).toHaveLength(0);
  });
});

describe("formato", () => {
  it("escribe valores y fechas como en Colombia", () => {
    expect(money(123456789)).toBe("$ 1.234.567,89");
    expect(money(-5000)).toBe("−$ 50");
    expect(shortDate("2026-11-03")).toBe("3 nov");
    expect(period(result)).toBe("1 nov al 4 nov de 2026");
    expect(plural(1, "cruce", "cruces")).toBe("1 cruce");
    expect(plural(1200, "cruce", "cruces")).toBe("1.200 cruces");
  });
});
