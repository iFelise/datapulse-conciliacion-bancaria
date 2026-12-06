import { useId, useState } from "react";
import type { FilePreview, Mapping, Side } from "../lib/api";
import { plural } from "../lib/sheet";

export interface Loaded {
  file: File | null;
  preview: FilePreview | null;
  mapping: Mapping | null;
  loading: boolean;
  error: string;
}

const COPY = {
  bank: {
    title: "Banco",
    hint: "El extracto o los movimientos del mes, como los descargas del banco.",
    reference: "Referencia",
    text: "Descripción",
  },
  sales: {
    title: "Ventas",
    hint: "Las facturas del mismo periodo, exportadas de tu programa o de tu Excel.",
    reference: "Factura",
    text: "Cliente",
  },
};

interface Props {
  side: Side;
  value: Loaded;
  onFile: (file: File) => void;
  onReread: (sheet: string | null, headerRow?: number) => void;
  onMapping: (mapping: Mapping) => void;
}

export function FileHalf({ side, value, onFile, onReread, onMapping }: Props) {
  const id = useId();
  const [over, setOver] = useState(false);
  const { file, preview, mapping, loading, error } = value;
  const copy = COPY[side];

  return (
    <section className={`half half-${side}`} aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="half-title">
        {copy.title}
      </h2>
      <label
        className="drop"
        data-over={over || undefined}
        data-filled={!!file || undefined}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          const dropped = event.dataTransfer.files[0];
          if (dropped) onFile(dropped);
        }}
      >
        <input
          type="file"
          className="sr-only"
          accept=".xlsx,.xlsm,.xls,.csv,.txt,.tsv"
          aria-label={`Archivo de ${copy.title.toLowerCase()}`}
          aria-describedby={`${id}-status`}
          onChange={(event) => {
            const chosen = event.target.files?.[0];
            event.target.value = ""; // permite elegir el mismo archivo después de corregirlo
            if (chosen) onFile(chosen);
          }}
        />
        <span className="drop-name">{file ? file.name : "Elige un archivo o suéltalo aquí"}</span>
        <span className="drop-hint">
          {loading ? "Leyendo…" : preview ? `${plural(preview.rows, "fila", "filas")} con datos. Cambiar archivo` : copy.hint}
        </span>
      </label>
      <p id={`${id}-status`} role="alert" className="error">
        {error}
      </p>
      {preview && mapping && (
        <Columns {...{ side, preview, mapping, onMapping, onReread }} disabled={loading} />
      )}
    </section>
  );
}

export const validYear = (year: number | null) =>
  year !== null && Number.isInteger(year) && year >= 1990 && year <= 2100;

type ColumnsProps = Pick<Props, "side" | "onMapping" | "onReread"> & {
  preview: FilePreview;
  mapping: Mapping;
  disabled: boolean;
};

type Role = "date" | "amount" | "credit" | "debit" | "direction" | "reference" | "text";

function Columns({ side, preview, mapping, disabled, onMapping, onReread }: ColumnsProps) {
  const id = useId();
  const copy = COPY[side];
  const split = side === "bank" && mapping.amount === null && mapping.credit !== null;
  const [separate, setSeparate] = useState(split);
  const [seen, setSeen] = useState(preview);
  if (seen !== preview) {
    // Otra hoja u otra fila de títulos trae otras columnas.
    setSeen(preview);
    setSeparate(split);
  }
  const roles: { role: Role; label: string; required?: boolean }[] = [
    { role: "date", label: "Fecha", required: true },
    ...(separate
      ? [
          { role: "credit" as const, label: "Entradas", required: true },
          { role: "debit" as const, label: "Salidas" },
        ]
      : [
          { role: "amount" as const, label: "Valor", required: true },
          ...(side === "bank" ? [{ role: "direction" as const, label: "Débito o crédito" }] : []),
        ]),
    { role: "reference", label: copy.reference },
    { role: "text", label: copy.text },
  ];
  const needsYear = mapping.date !== null && preview.short_dates.includes(mapping.date);
  const doubt = [mapping.amount, mapping.credit, mapping.debit]
    .map((column) => (column === null ? undefined : preview.thousands[column]))
    .find(Boolean);
  const shown = roles.filter(({ role }) => mapping[role] !== null);

  return (
    <fieldset className="columns" disabled={disabled}>
      <legend>Qué columna es cada cosa</legend>
      <div className="fields">
        {roles.map(({ role, label, required }) => (
          <label key={role} className="field">
            <span>{label}</span>
            <select
              value={mapping[role] ?? ""}
              aria-invalid={required && mapping[role] === null}
              onChange={(event) =>
                onMapping({
                  ...mapping,
                  [role]: event.target.value === "" ? null : Number(event.target.value),
                  // Otra columna de valor puede no tener la misma duda.
                  ...((role === "amount" || role === "credit" || role === "debit") && { decimal: "" as const }),
                })
              }
            >
              <option value="">{required ? "Elige la columna" : "No está en el archivo"}</option>
              {preview.columns.map((name, index) => (
                <option key={index} value={index}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        ))}
        {needsYear && (
          <label className="field">
            <span>Año del último movimiento</span>
            <input
              type="number"
              min={1990}
              max={2100}
              value={mapping.year ?? ""}
              aria-invalid={!validYear(mapping.year)}
              onChange={(event) => onMapping({ ...mapping, year: event.target.value === "" ? null : Number(event.target.value) })}
            />
          </label>
        )}
        {preview.sheets.length > 1 && (
          <label className="field">
            <span>Hoja</span>
            <select value={mapping.sheet ?? ""} onChange={(event) => onReread(event.target.value)}>
              {preview.sheets.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
        )}
        <label className="field">
          <span>Fila de títulos</span>
          <input
            key={mapping.header_row}
            type="number"
            min={0}
            max={10000}
            defaultValue={mapping.header_row ?? 0}
            aria-describedby={`${id}-header`}
            onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
            onBlur={(event) => {
              const row = event.target.valueAsNumber;
              if (Number.isInteger(row) && row >= 0 && row <= 10000) {
                if (row !== mapping.header_row) onReread(mapping.sheet, row);
              } else event.target.value = String(mapping.header_row ?? 0);
            }}
          />
        </label>
      </div>
      <p id={`${id}-header`} className="note">
        Escribe 0 en la fila de títulos si el archivo no tiene.
        {side === "bank" && (
          <>
            {" "}
            <button
              type="button"
              className="link"
              onClick={() => {
                setSeparate(!separate);
                onMapping({ ...mapping, amount: null, credit: null, debit: null, direction: null, decimal: "" });
              }}
            >
              {separate ? "El valor viene en una sola columna" : "Las entradas y salidas vienen separadas"}
            </button>
          </>
        )}
      </p>
      {doubt && (
        <p className="note">
          {mapping.decimal ? `${doubt} se lee con tres decimales.` : `${doubt} se lee en miles.`}{" "}
          <button
            type="button"
            className="link"
            onClick={() => onMapping({ ...mapping, decimal: mapping.decimal ? "" : doubt.includes(",") ? "," : "." })}
          >
            {mapping.decimal ? "Son miles" : "Son decimales"}
          </button>
        </p>
      )}
      {shown.length > 0 && (
        <div className="sample" tabIndex={0} role="region" aria-label={`Primeras filas de ${copy.title.toLowerCase()}`}>
          <table>
            <thead>
              <tr>
                {shown.map(({ role, label }) => (
                  <th key={role} scope="col">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {preview.sample.map((row, index) => (
                <tr key={index}>
                  {shown.map(({ role }) => (
                    <td key={role}>{row[mapping[role]!]}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </fieldset>
  );
}
