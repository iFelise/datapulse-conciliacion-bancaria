import { useDeferredValue, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import type { Entry, Result } from "../lib/api";
import { figure, money, period, plural, search, shortDate, tally, total, type Line, type State } from "../lib/sheet";
import { Plot, Totals } from "./Plot";

const PAGE = 100;
const cents = (entry: Entry) => entry.cents;

type Filter = State | "all";
const FILTERS: [Filter, string][] = [
  ["all", "Todo"],
  ["review", "Por revisar"],
  ["only_bank", "Falta en ventas"],
  ["only_sales", "Falta en el banco"],
  ["match", "Conciliado"],
];

const EMPTY: Record<Filter, string> = {
  all: "No hay movimientos.",
  review: "No queda nada por revisar. Ya puedes descargar el Excel.",
  only_bank: "Todos los pagos del banco tienen su venta.",
  only_sales: "Todas las ventas llegaron al banco.",
  match: "Todavía no hay cruces conciliados.",
};

export type Decide = (group: string, decision: "accepted" | "rejected" | null) => void;

interface Props {
  result: Result;
  lines: Line[];
  decide: Decide;
  downloading: boolean;
  error: string;
  onDownload: () => void;
  onBack: () => void;
}

export function Sheet({ result, lines, decide, downloading, error, onDownload, onBack }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [undo, setUndo] = useState<{ group: string; text: string } | null>(null);
  // Las tintas se imprimen una vez, al llegar el resultado; filtrar o decidir no repite la animación.
  const [fresh, setFresh] = useState(true);
  const title = useRef<HTMLHeadingElement>(null);
  const deferredQuery = useDeferredValue(query);

  const counts = useMemo(() => tally(lines), [lines]);
  const visible = useMemo(
    () => search(filter === "all" ? lines : lines.filter((line) => line.state === filter), deferredQuery),
    [lines, filter, deferredQuery],
  );
  const shown = filter === "all" ? "match" : filter;
  const loose = counts.only_bank.lines + counts.only_sales.lines;

  // La hoja reemplaza al formulario: el lector de pantalla y el teclado empiezan en el resultado.
  useEffect(() => title.current?.focus({ preventScroll: true }), []);

  // La columna de valores se ajusta a la cifra más larga.
  const digits = useMemo(
    () => [...result.bank, ...result.sales].reduce((most, entry) => Math.max(most, figure(entry.cents).length), 9),
    [result],
  );
  const scale = useMemo(() => lines.reduce((most, l) => Math.max(most, total(l.bank), total(l.sales)), 1), [lines]);

  const show = (next: Filter) => {
    setFresh(false);
    setFilter(next);
    setLimit(PAGE);
  };

  const onDecide = (line: Line, decision: "accepted" | "rejected" | null) => {
    setFresh(false);
    const reviews = visible.filter((l) => l.state === "review");
    const next = reviews[reviews.indexOf(line) + 1] ?? reviews.find((l) => l !== line);
    decide(line.group!, decision);
    const name = line.sales[0]?.reference || money(total(line.bank.length ? line.bank : line.sales));
    setUndo(decision && { group: line.group!, text: `${name}: ${decision === "accepted" ? "conciliado" : "separado"}.` });
    // El botón usado desaparece: el foco pasa a la siguiente duda para seguir con el teclado.
    requestAnimationFrame(() => {
      const target = line.state === "review" && next ? document.getElementById(`yes-${next.group}`) : null;
      (target ?? title.current)?.focus({ preventScroll: true });
    });
  };

  return (
    <>
      <header className="bar bar-result">
        <p className="brand">Datapulse</p>
        <div className="filters" role="group" aria-label="Mostrar">
          {FILTERS.map(([key, name]) => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => show(key)}>
              {name} <span>{key === "all" ? lines.length : counts[key].lines}</span>
            </button>
          ))}
        </div>
        <button type="button" className="download" onClick={onDownload} disabled={downloading}>
          {downloading ? "Preparando…" : "Descargar Excel"}
        </button>
      </header>
      <main className="page" data-fresh={fresh || undefined}>
        <Totals bank={total(result.bank)} sales={total(result.sales)} />
        <div className="result-head">
          <div>
            <h1 ref={title} tabIndex={-1}>
              {counts.review.lines
                ? `${counts.review.lines === 1 ? "Queda" : "Quedan"} ${plural(counts.review.lines, "cruce", "cruces")} por revisar`
                : loose
                  ? `${plural(loose, "movimiento", "movimientos")} sin pareja`
                  : "Todo cuadra"}
            </h1>
            <p>
              Del {period(result)}. {STATE_NAME[shown]}: {money(counts[shown].cents)}.
            </p>
          </div>
          <button type="button" className="button-quiet" onClick={onBack}>
            Cambiar archivos
          </button>
          <input
            type="search"
            className="search"
            aria-label="Buscar en la hoja"
            placeholder="Factura, cliente o valor"
            value={query}
            onChange={(event) => {
              setFresh(false);
              setQuery(event.target.value);
              setLimit(PAGE);
            }}
          />
        </div>
        <p role="alert" className="error">
          {error}
        </p>

        <div className="ledger" style={{ "--digits": digits } as CSSProperties}>
          <div className="ledger-head" aria-hidden="true">
            <span className="bank-text">Banco</span>
            <span className="sales-text">Ventas</span>
          </div>
          {visible.length ? (
            <ol>
              {visible.slice(0, limit).map((line) => (
                <Row key={line.key} line={line} scale={scale} onDecide={onDecide} />
              ))}
            </ol>
          ) : (
            <p className="empty">{query.trim() ? `Nada coincide con «${query.trim()}».` : EMPTY[filter]}</p>
          )}
        </div>
        {visible.length > limit && (
          <button type="button" className="button-quiet more" onClick={() => setLimit(limit + PAGE)}>
            Mostrar {Math.min(PAGE, visible.length - limit)} más de {visible.length - limit}
          </button>
        )}

        {result.search_limited && (
          <p className="note">
            Hay tantos movimientos parecidos que no se probaron todas las sumas de varias facturas. Con un periodo más corto
            la búsqueda es completa.
          </p>
        )}
        {result.skipped.length > 0 && <Outside result={result} />}

        <div className="undo" role="status">
          {undo && (
            <p>
              {undo.text}
              <button
                type="button"
                onClick={() => {
                  decide(undo.group, null);
                  setUndo(null);
                  title.current?.focus({ preventScroll: true });
                }}
              >
                Deshacer
              </button>
            </p>
          )}
        </div>
      </main>
    </>
  );
}

const STATE_NAME: Record<State, string> = {
  match: "Conciliado",
  review: "Por revisar",
  only_bank: "Falta en ventas",
  only_sales: "Falta en el banco",
};

function Row({ line, scale, onDecide }: { line: Line; scale: number; onDecide: (line: Line, d: "accepted" | "rejected" | null) => void }) {
  const [open, setOpen] = useState(false);
  const matched = line.state === "match";
  return (
    <li className="row" data-state={line.state}>
      <Movements side="bank" entries={line.bank} />
      <div className="mark">
        {matched ? (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} title="Ver por qué cuadra">
            <span className="sr-only">Conciliado. Ver por qué</span>
            <Plot bank={line.bank.map(cents)} sales={line.sales.map(cents)} scale={scale} />
          </button>
        ) : (
          <>
            <span className="sr-only">{STATE_NAME[line.state]}</span>
            <Plot bank={line.bank.map(cents)} sales={line.sales.map(cents)} scale={scale} />
          </>
        )}
      </div>
      <Movements side="sales" entries={line.sales} />
      {(!matched || open) && (
        <div className="why">
          <p>{line.reason}</p>
          {line.state === "review" && (
            <div className="verdict">
              <button type="button" id={`yes-${line.group}`} className="yes" onClick={() => onDecide(line, "accepted")}>
                Sí cuadra
              </button>
              <button type="button" className="no" onClick={() => onDecide(line, "rejected")}>
                No cuadra
              </button>
            </div>
          )}
          {line.decided ? (
            <button type="button" className="link" onClick={() => onDecide(line, null)}>
              Deshacer
            </button>
          ) : (
            matched && (
              <button type="button" className="link" onClick={() => onDecide(line, "rejected")}>
                Separar
              </button>
            )
          )}
        </div>
      )}
    </li>
  );
}

function Movements({ side, entries }: { side: "bank" | "sales"; entries: Entry[] }) {
  const name = side === "bank" ? "Banco" : "Ventas";
  return (
    <div className={`side side-${side}`}>
      <span className="sr-only">{name}</span>
      {entries.length ? (
        <ul>
          {entries.map((entry) => (
            <li key={entry.row}>
              <time dateTime={entry.date}>{shortDate(entry.date)}</time>
              <span className="what">
                {side === "sales" && entry.reference && <b>{entry.reference}</b>}{" "}
                {entry.text || (side === "bank" && entry.reference) || `Fila ${entry.row}`}
              </span>
              <span className="value">{figure(entry.cents)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <span className="missing">
          Falta<span className="missing-where">{side === "bank" ? " en el banco" : " en ventas"}</span>
        </span>
      )}
    </div>
  );
}

function Outside({ result }: { result: Result }) {
  const unreadable = result.skipped.filter((s) => s.kind === "unreadable").length;
  return (
    <details className="outside">
      <summary>
        {plural(result.skipped.length, "fila quedó", "filas quedaron")} fuera del cruce
        {unreadable > 0 && `, ${unreadable} sin leer`}
      </summary>
      <ul>
        {result.skipped.slice(0, 200).map((item) => (
          <li key={`${item.side}-${item.row}`}>
            <span>
              {item.side === "bank" ? "Banco" : "Ventas"}, fila {item.row}
            </span>
            <span className="what">{item.text}</span>
            <span>{item.reason}</span>
            <span className="value">{item.cents === null ? "" : figure(item.cents)}</span>
          </li>
        ))}
      </ul>
      {result.skipped.length > 200 && <p className="note">El Excel trae la lista completa.</p>}
    </details>
  );
}
