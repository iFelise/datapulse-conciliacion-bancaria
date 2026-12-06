export type Side = "bank" | "sales";

export interface Mapping {
  sheet: string | null;
  header_row: number | null;
  date: number | null;
  amount: number | null;
  credit: number | null;
  debit: number | null;
  direction: number | null;
  reference: number | null;
  text: number | null;
  year: number | null;
  decimal: "" | "." | ",";
}

export interface FilePreview {
  sheets: string[];
  columns: string[];
  rows: number;
  sample: string[][];
  /** Columnas con fechas sin año. */
  short_dates: number[];
  /** Columnas donde 420.000 puede ser miles o decimales, con un ejemplo. */
  thousands: Record<number, string>;
  mapping: Mapping;
}

export interface Entry {
  row: number;
  date: string;
  cents: number;
  reference: string;
  text: string;
}

export interface Group {
  id: string;
  status: "match" | "review";
  confidence: "alta" | "media" | "baja";
  reason: string;
  bank: number[];
  sales: number[];
}

export interface Skipped {
  side: Side;
  row: number;
  kind: "outflow" | "unreadable";
  reason: string;
  text: string;
  cents: number | null;
}

export interface Result {
  bank: Entry[];
  sales: Entry[];
  groups: Group[];
  only_bank: { entry: number; reason: string }[];
  only_sales: { entry: number; reason: string }[];
  skipped: Skipped[];
  search_limited: boolean;
}

export interface Request {
  bank: File;
  sales: File;
  config: { bank: Mapping; sales: Mapping; tolerance_days: number; accepted?: string[]; rejected?: string[] };
}

async function post(path: string, body: FormData): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, { method: "POST", body });
  } catch {
    throw new Error("No se pudo enviar el archivo. Revisa la conexión o, si lo cambiaste, elígelo de nuevo.");
  }
  if (response.ok) return response;
  const detail = await response.json().then(
    (data: { detail?: unknown }) => data.detail,
    () => null,
  );
  throw new Error(typeof detail === "string" ? detail : "El servidor no respondió. Intenta de nuevo en un momento.");
}

/** Un servidor intermedio puede responder una página en vez de datos, o cortar la descarga. */
async function content<T>(read: Promise<T>): Promise<T> {
  return read.catch(() => {
    throw new Error("La respuesta del servidor llegó incompleta. Intenta de nuevo en un momento.");
  });
}

function form({ bank, sales, config }: Request): FormData {
  const body = new FormData();
  body.set("bank", bank);
  body.set("sales", sales);
  body.set("config", JSON.stringify(config));
  return body;
}

export async function previewFile(file: File, side: Side, sheet?: string | null, headerRow?: number) {
  const body = new FormData();
  body.set("file", file);
  body.set("side", side);
  if (sheet) body.set("sheet", sheet);
  if (headerRow !== undefined) body.set("header_row", String(headerRow));
  return content<FilePreview>((await post("/api/preview", body)).json());
}

export async function reconcile(request: Request) {
  return content<Result>((await post("/api/reconcile", form(request))).json());
}

export async function downloadReport(request: Request) {
  return content((await post("/api/report", form(request))).blob());
}

export async function sampleFile(name: string) {
  const response = await fetch(`/ejemplo/${name}`);
  if (!response.ok) throw new Error("No se pudo cargar el ejemplo. Intenta de nuevo.");
  return new File([await response.blob()], name);
}
