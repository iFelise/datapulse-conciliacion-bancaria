import { useEffect, useMemo, useRef, useState } from "react";
import { FileHalf, validYear, type Loaded } from "./components/FileHalf";
import { Sheet } from "./components/Sheet";
import { downloadReport, previewFile, reconcile, sampleFile, type Request, type Result, type Side } from "./lib/api";
import { buildLines, type Decisions } from "./lib/sheet";

const MAX_BYTES = 5 * 1024 * 1024;
const EMPTY: Loaded = { file: null, preview: null, mapping: null, loading: false, error: "" };

const message = (error: unknown) => (error instanceof Error ? error.message : "Algo falló. Intenta de nuevo.");

export function App() {
  const [files, setFiles] = useState<Record<Side, Loaded>>({ bank: EMPTY, sales: EMPTY });
  const [margin, setMargin] = useState("3");
  const [result, setResult] = useState<Result | null>(null);
  // El Excel sale de lo mismo que se ve en pantalla, aunque el formulario cambie mientras se concilia.
  const [used, setUsed] = useState<Request | null>(null);
  const [decisions, setDecisions] = useState<Decisions>({});
  const [editing, setEditing] = useState(true);
  const [busy, setBusy] = useState<"" | "reconcile" | "sample" | "report">("");
  const [error, setError] = useState("");
  const reads = useRef({ bank: 0, sales: 0 });

  const patch = (side: Side, change: Partial<Loaded>) =>
    setFiles((current) => ({ ...current, [side]: { ...current[side], ...change } }));

  const lines = useMemo(() => (result ? buildLines(result, decisions) : []), [result, decisions]);

  // Las decisiones viven solo en esta página: avisar antes de perderlas.
  const unsaved = Object.keys(decisions).length > 0;
  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [unsaved]);

  async function read(side: Side, file: File, sheet?: string | null, headerRow?: number) {
    const turn = ++reads.current[side]; // si eligen otro archivo mientras se lee este, gana el último
    const isNew = sheet === undefined;
    setError("");
    setDecisions({});
    patch(side, { file, loading: true, error: "", ...(isNew && { preview: null, mapping: null }) });
    try {
      if (file.size > MAX_BYTES) throw new Error("El archivo pesa más de 5 MB. Exporta un periodo más corto.");
      const preview = await previewFile(file, side, sheet, headerRow);
      if (turn === reads.current[side]) patch(side, { preview, mapping: preview.mapping, loading: false });
    } catch (problem) {
      if (turn === reads.current[side]) patch(side, { loading: false, error: message(problem) });
    }
  }

  function request(): Request | string {
    const { bank, sales } = files;
    if (!bank.file || !sales.file) return "Faltan archivos: sube el del banco y el de ventas.";
    if (!bank.mapping || !sales.mapping) return "Uno de los archivos no se pudo leer. Cámbialo para seguir.";
    const days = Number(margin);
    if (margin.trim() === "" || !Number.isInteger(days) || days < 0 || days > 60)
      return "El margen va de 0 a 60 días.";
    for (const [name, { mapping, preview }] of [["banco", bank], ["ventas", sales]] as const) {
      if (mapping!.date === null || (mapping!.amount === null && mapping!.credit === null))
        return `Elige las columnas de fecha y valor en ${name}.`;
      if (preview!.short_dates.includes(mapping!.date) && !validYear(mapping!.year))
        return `Las fechas de ${name} no tienen año. Escríbelo junto a las columnas.`;
    }
    return {
      bank: bank.file,
      sales: sales.file,
      config: { bank: bank.mapping, sales: sales.mapping, tolerance_days: days },
    };
  }

  async function run(data: Request) {
    const next = await reconcile(data);
    const known = new Set(next.groups.map((group) => group.id));
    setDecisions((current) => Object.fromEntries(Object.entries(current).filter(([id]) => known.has(id))));
    setResult(next);
    setUsed(data);
    setEditing(false);
    scrollTo(0, 0);
  }

  async function attempt(kind: typeof busy, task: () => Promise<void>) {
    setBusy(kind);
    setError("");
    try {
      await task();
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy("");
    }
  }

  const onSubmit = () => {
    const data = request();
    if (typeof data === "string") setError(data);
    else void attempt("reconcile", () => run(data));
  };

  const onSample = () =>
    attempt("sample", async () => {
      const [bank, sales] = await Promise.all([
        sampleFile("extracto-noviembre.xlsx"),
        sampleFile("ventas-noviembre.csv"),
      ]);
      const [bankPreview, salesPreview] = await Promise.all([previewFile(bank, "bank"), previewFile(sales, "sales")]);
      reads.current = { bank: reads.current.bank + 1, sales: reads.current.sales + 1 };
      setDecisions({});
      setMargin("3");
      setFiles({
        bank: { ...EMPTY, file: bank, preview: bankPreview, mapping: bankPreview.mapping },
        sales: { ...EMPTY, file: sales, preview: salesPreview, mapping: salesPreview.mapping },
      });
      await run({ bank, sales, config: { bank: bankPreview.mapping, sales: salesPreview.mapping, tolerance_days: 3 } });
    });

  const onDownload = () =>
    attempt("report", async () => {
      const chosen = (value: string) => Object.keys(decisions).filter((id) => decisions[id] === value);
      const blob = await downloadReport({
        ...used!,
        config: { ...used!.config, accepted: chosen("accepted"), rejected: chosen("rejected") },
      });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `conciliacion-${result!.bank[0].date.slice(0, 7)}.xlsx`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    });

  return result && !editing ? (
    <Sheet
      result={result}
      lines={lines}
      decide={(group, decision) =>
        setDecisions(({ [group]: _, ...rest }) => (decision ? { ...rest, [group]: decision } : rest))
      }
      downloading={busy === "report"}
      error={error}
      onDownload={onDownload}
      onBack={() => {
        setError("");
        setEditing(true);
        scrollTo(0, 0);
      }}
    />
  ) : (
    <>
      <header className="bar">
        <p className="brand">Datapulse</p>
        <p className="privacy">Tus archivos se leen, se cruzan y no se guardan.</p>
      </header>
      <main className="page">
        <div className="intro">
          <div>
            <h1>Cruza el extracto del banco con tus ventas</h1>
            <p>Datapulse marca lo que cuadra, explica lo que falta y te entrega un Excel para el contador.</p>
          </div>
          <button type="button" className="button" onClick={onSample} disabled={busy !== ""}>
            {busy === "sample" ? "Cargando el ejemplo…" : "Probar con un ejemplo"}
          </button>
        </div>
        <form
          className="plates"
          onSubmit={(event) => {
            event.preventDefault();
            onSubmit();
          }}
          noValidate
        >
          {(["bank", "sales"] as const).map((side) => (
            <FileHalf
              key={side}
              side={side}
              value={files[side]}
              onFile={(file) => read(side, file)}
              onReread={(sheet, headerRow) => read(side, files[side].file!, sheet, headerRow)}
              onMapping={(mapping) => {
                setError("");
                setDecisions({});
                patch(side, { mapping });
              }}
            />
          ))}
          <div className="submit">
            <label>
              Margen entre la venta y el pago
              <span className="submit-days">
                <input
                  type="number"
                  min={0}
                  max={60}
                  value={margin}
                  onChange={(event) => setMargin(event.target.value)}
                />
                días
              </span>
            </label>
            <button className="button-press" disabled={busy !== "" || files.bank.loading || files.sales.loading}>
              {busy === "reconcile" ? "Conciliando…" : "Conciliar"}
            </button>
            <p role="alert" className="error">
              {error}
            </p>
          </div>
        </form>
      </main>
    </>
  );
}
