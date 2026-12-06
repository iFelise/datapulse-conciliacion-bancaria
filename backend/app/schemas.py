from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Column = Annotated[int, Field(ge=0, lt=60)] | None


class Mapping(BaseModel):
    """Qué columna cumple cada papel. El valor llega en una columna o separado en entradas y salidas."""

    sheet: str | None = Field(default=None, max_length=100)
    header_row: int | None = Field(default=None, ge=0, le=10_000)
    date: Column = None
    amount: Column = None
    credit: Column = None
    debit: Column = None
    direction: Column = None  # «D» o «C» cuando el valor siempre viene en positivo
    reference: Column = None
    text: Column = None
    year: int | None = Field(default=None, ge=1990, le=2100)  # para fechas escritas sin año
    decimal: Literal["", ".", ","] = ""  # separador decimal, si la persona aclaró que no son miles


class Config(BaseModel):
    bank: Mapping
    sales: Mapping
    tolerance_days: int = Field(default=3, ge=0, le=60)
    accepted: list[str] = Field(default=[], max_length=10_000)
    rejected: list[str] = Field(default=[], max_length=10_000)


class FilePreview(BaseModel):
    sheets: list[str]
    columns: list[str]
    rows: int
    sample: list[list[str]]
    short_dates: list[int]
    thousands: dict[int, str]
    mapping: Mapping


class EntryOut(BaseModel):
    row: int
    date: date
    cents: int
    reference: str
    text: str


class GroupOut(BaseModel):
    id: str
    status: Literal["match", "review"]
    confidence: Literal["alta", "media", "baja"]
    reason: str
    bank: list[int]
    sales: list[int]


class LooseOut(BaseModel):
    entry: int
    reason: str


class SkippedOut(BaseModel):
    side: Literal["bank", "sales"]
    row: int
    kind: Literal["outflow", "unreadable"]
    reason: str
    text: str
    cents: int | None


class Result(BaseModel):
    """En los grupos, `bank` y `sales` son posiciones en las listas de movimientos, no filas del archivo."""

    bank: list[EntryOut]
    sales: list[EntryOut]
    groups: list[GroupOut]
    only_bank: list[LooseOut]
    only_sales: list[LooseOut]
    skipped: list[SkippedOut]
    search_limited: bool
