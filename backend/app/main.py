"""API sin memoria: los archivos se leen, se cruzan y se descartan en la misma petición."""

import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.matching import Outcome, apply_decisions, group_id, reconcile
from app.parsing import cell_text
from app.reader import (
    MAX_FILE_BYTES,
    Entry,
    ReadError,
    Side,
    Skipped,
    column_doubts,
    extract,
    read_table,
    suggest_mapping,
)
from app.report import build_report
from app.schemas import Config, FilePreview, Mapping, Result

MAX_BODY_BYTES = 2 * MAX_FILE_BYTES + 1024 * 1024
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}

app = FastAPI(
    title="DATAPULSE API",
    description="Conciliación del extracto bancario contra las ventas.",
    version="0.1.0",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


@app.middleware("http")
async def limits_and_headers(request: Request, call_next):
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,15}", length):  # sin tamaño declarado no se puede acotar la memoria
            return JSONResponse({"detail": "Falta el tamaño de la solicitud."}, status_code=411)
        if int(length) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Cada archivo puede pesar máximo 5 MB."}, status_code=413)
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


@app.exception_handler(ReadError)
async def read_error(_: Request, error: ReadError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=422)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
    return JSONResponse({"detail": "La solicitud está incompleta o tiene datos no válidos."}, status_code=422)


SLOTS = asyncio.Semaphore(4)
WAIT_SECONDS = 20


async def turn() -> AsyncIterator[None]:
    """Conciliar ocupa el procesador: se atienden pocas a la vez y el resto espera su turno."""
    try:
        await asyncio.wait_for(SLOTS.acquire(), WAIT_SECONDS)
    except TimeoutError as error:
        raise HTTPException(503, "Hay muchas conciliaciones en curso. Intenta de nuevo en un minuto.") from error
    try:
        yield
    finally:
        SLOTS.release()


IN_TURN = [Depends(turn, scope="function")]


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/preview", dependencies=IN_TURN)
def preview(
    file: Annotated[UploadFile, File()],
    side: Annotated[Side, Form()],
    sheet: Annotated[str | None, Form(max_length=100)] = None,
    header_row: Annotated[int | None, Form(ge=0, le=10_000)] = None,
) -> FilePreview:
    """Muestra qué se entendió del archivo y propone qué columna es cada cosa."""
    table = read_table(file.file.read(), sheet, header_row)
    body = table.body
    short_dates, thousands = column_doubts(table)
    return FilePreview(
        sheets=table.sheets,
        columns=table.columns,
        rows=len(body),
        sample=[[cell_text(c) for c in row] + [""] * (table.width - len(row)) for _, row in body[:4]],
        short_dates=short_dates,
        thousands=thousands,
        mapping=suggest_mapping(table, side),
    )


def _load(upload: UploadFile, mapping: Mapping, side: Side) -> tuple[list[Entry], list[Skipped]]:
    entries, skipped = extract(read_table(upload.file.read(), mapping.sheet, mapping.header_row), mapping, side)
    if not entries:
        name = "entradas de dinero en el extracto" if side == "bank" else "ventas en el archivo"
        raise ReadError(f"No se encontraron {name}. Revisa las columnas de fecha y valor.")
    return entries, skipped


def _run(
    bank: UploadFile, sales: UploadFile, raw_config: str
) -> tuple[Config, Outcome, list[Entry], list[Entry], list[Skipped]]:
    try:
        config = Config.model_validate_json(raw_config)
    except ValidationError as error:
        raise ReadError("La configuración no es válida. Revisa las columnas y los días de margen.") from error
    bank_entries, bank_skipped = _load(bank, config.bank, "bank")
    sales_entries, sales_skipped = _load(sales, config.sales, "sales")
    outcome = reconcile(bank_entries, sales_entries, config.tolerance_days)
    return config, outcome, bank_entries, sales_entries, bank_skipped + sales_skipped


@app.post("/api/reconcile", dependencies=IN_TURN)
def reconcile_files(
    bank: Annotated[UploadFile, File()], sales: Annotated[UploadFile, File()], config: Annotated[str, Form()]
) -> Result:
    _, outcome, bank_entries, sales_entries, skipped = _run(bank, sales, config)
    return Result.model_validate(
        {
            "bank": [asdict(e) for e in bank_entries],
            "sales": [asdict(e) for e in sales_entries],
            "groups": [{"id": group_id(g, bank_entries, sales_entries), **asdict(g)} for g in outcome.groups],
            "only_bank": [{"entry": i, "reason": reason} for i, reason in outcome.only_bank.items()],
            "only_sales": [{"entry": i, "reason": reason} for i, reason in outcome.only_sales.items()],
            "skipped": [asdict(s) for s in skipped],
            "search_limited": outcome.search_limited,
        }
    )


@app.post("/api/report", dependencies=IN_TURN)
def report(
    bank: Annotated[UploadFile, File()], sales: Annotated[UploadFile, File()], config: Annotated[str, Form()]
) -> Response:
    """Repite el mismo cruce y le aplica las decisiones: así no hace falta guardar nada."""
    parsed, outcome, bank_entries, sales_entries, skipped = _run(bank, sales, config)
    final = apply_decisions(outcome, bank_entries, sales_entries, set(parsed.accepted), set(parsed.rejected))
    return Response(
        build_report(final, bank_entries, sales_entries, skipped),
        media_type=XLSX,
        headers={"Content-Disposition": 'attachment; filename="conciliacion.xlsx"'},
    )
