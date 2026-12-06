import type { Entry, Result } from "./api";

export type State = "match" | "review" | "only_bank" | "only_sales";
export type Decisions = Record<string, "accepted" | "rejected">;

/** Un renglón de la hoja: un cruce, o un movimiento que quedó sin pareja. */
export interface Line {
  key: string;
  state: State;
  bank: Entry[];
  sales: Entry[];
  reason: string;
  /** Cruce del que viene, si lo hay: permite decidir o deshacer. */
  group?: string;
  decided: boolean;
}

const SEPARATED = "Separado a mano.";

export function buildLines(result: Result, decisions: Decisions): Line[] {
  const lines: Line[] = [];
  const loose = (state: "only_bank" | "only_sales", entry: Entry, reason: string, group?: string) =>
    lines.push({
      key: `${state}-${entry.row}`,
      state,
      bank: state === "only_bank" ? [entry] : [],
      sales: state === "only_sales" ? [entry] : [],
      reason,
      group,
      decided: group !== undefined,
    });

  for (const group of result.groups) {
    const bank = group.bank.map((i) => result.bank[i]);
    const sales = group.sales.map((i) => result.sales[i]);
    const decision = decisions[group.id];
    if (decision === "rejected") {
      bank.forEach((entry) => loose("only_bank", entry, SEPARATED, group.id));
      sales.forEach((entry) => loose("only_sales", entry, SEPARATED, group.id));
    } else {
      const state = decision === "accepted" ? "match" : group.status;
      lines.push({ key: group.id, state, bank, sales, reason: group.reason, group: group.id, decided: !!decision });
    }
  }
  result.only_bank.forEach(({ entry, reason }) => loose("only_bank", result.bank[entry], reason));
  result.only_sales.forEach(({ entry, reason }) => loose("only_sales", result.sales[entry], reason));

  const first = (line: Line) => (line.bank[0] ?? line.sales[0]).date;
  return lines.sort((a, b) => first(a).localeCompare(first(b)));
}

export const total = (entries: Entry[]) => entries.reduce((sum, entry) => sum + entry.cents, 0);

export interface Tally {
  lines: number;
  movements: number;
  cents: number;
}

export function tally(lines: Line[]): Record<State, Tally> {
  const empty = (): Tally => ({ lines: 0, movements: 0, cents: 0 });
  const out = { match: empty(), review: empty(), only_bank: empty(), only_sales: empty() };
  for (const line of lines) {
    const item = out[line.state];
    item.lines += 1;
    item.movements += line.bank.length + line.sales.length;
    item.cents += line.bank.length ? total(line.bank) : total(line.sales);
  }
  return out;
}

const fold = (text: string) =>
  text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();

/** Busca por factura, cliente, descripción o valor (con o sin puntos). */
export function search(lines: Line[], query: string): Line[] {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return lines;
  return lines.filter((line) => {
    const text = [...line.bank, ...line.sales]
      .map((e) => fold(`${e.reference} ${e.text} ${money(e.cents)} ${Math.trunc(e.cents / 100)}`))
      .join(" ");
    return words.every((word) => text.includes(word));
  });
}

const whole = new Intl.NumberFormat("es-CO", { useGrouping: true, maximumFractionDigits: 0 });

/** Valor sin el signo de pesos, para las columnas. */
export function figure(cents: number): string {
  const absolute = Math.abs(cents);
  const fraction = absolute % 100;
  const text = whole.format(Math.trunc(absolute / 100)) + (fraction ? `,${String(fraction).padStart(2, "0")}` : "");
  return `${cents < 0 ? "−" : ""}${text}`;
}

export const money = (cents: number) => `${cents < 0 ? "−" : ""}$ ${figure(Math.abs(cents))}`;

const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** La fecha llega como AAAA-MM-DD; no pasa por Date para que la zona horaria no la mueva de día. */
export function shortDate(iso: string): string {
  const [, month, day] = iso.split("-").map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

export function period(result: Result): string {
  const dates = [...result.bank, ...result.sales].map((e) => e.date).sort();
  const [from, to] = [dates[0], dates[dates.length - 1]];
  const year = (iso: string) => iso.slice(0, 4);
  const start = year(from) === year(to) ? shortDate(from) : `${shortDate(from)} de ${year(from)}`;
  return `${start} al ${shortDate(to)} de ${year(to)}`;
}

export const plural = (count: number, one: string, many: string) => `${whole.format(count)} ${count === 1 ? one : many}`;
