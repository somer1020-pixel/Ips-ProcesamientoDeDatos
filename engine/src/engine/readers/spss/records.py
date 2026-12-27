"""Busca registros de una ola para revisarlos o eliminarlos del cálculo. Los datos personales no están en los casos leídos."""

from typing import Any

import polars as pl
from pydantic import BaseModel

from . import reader, split

EMPTY = "(vacío)"
MAX_VALUES = 60


class RecordsRequest(BaseModel):
    select: split.Selection | None = None
    drop: list[int] = []
    """Registros ya eliminados: no se muestran, salvo que se pidan en `only`."""
    only: list[int] | None = None
    id: str | None = None
    ids: list[str] = []
    variable: str | None = None
    value: str | None = None
    columns: list[str] = []
    offset: int = 0
    limit: int = 50
    every: bool = False
    """Devuelve también la posición de todos los que cumplen el filtro."""


def find(df: pl.DataFrame, meta: dict[str, dict[str, Any]], q: RecordsRequest) -> dict[str, Any]:
    df = df.with_columns(pl.int_range(df.height, eager=True).alias("\0fila"))
    if q.only is not None:
        df = df.filter(df["\0fila"].is_in(q.only))
    elif q.drop:
        df = df.filter(~df["\0fila"].is_in(q.drop))
    if q.select is not None:
        df = split.select(df, q.select)
    in_wave = df.height
    for name in [x for x in (q.id, q.variable, *q.columns) if x]:
        if name not in meta or name not in df.columns:
            raise ValueError(f"El archivo no tiene la variable {name}, o es un dato personal.")

    def identifiers(x: pl.DataFrame) -> list[str]:
        codes = split._codes(x[q.id]).to_list() if q.id else [None] * x.height
        return [c or f"fila {row + 1}" for c, row in zip(codes, x["\0fila"].to_list())]

    unknown: list[str] = []
    if q.ids:
        found = identifiers(df)
        wanted = set(q.ids)
        unknown = [x for x in q.ids if x not in set(found)]
        df = df.filter(pl.Series([x in wanted for x in found], dtype=pl.Boolean))
    values: list[dict[str, Any]] = []
    if q.variable:
        labels = dict(meta[q.variable]["options"])
        key = split._codes(df[q.variable]).fill_null(EMPTY)
        counts = sorted(key.value_counts().iter_rows(), key=lambda x: (x[0] == EMPTY, -x[1], x[0]))
        text = meta[q.variable]["kind"] == "text"
        values = [dict(value=v, label=_show(labels.get(v, v), text), cases=n) for v, n in counts[:MAX_VALUES]]
        if q.value is not None:
            df = df.filter(key == q.value)
    page = df.slice(max(0, q.offset), max(0, min(q.limit, 5000)))
    shown = {c: _cells(page[c], meta[c]) for c in q.columns}
    rows = [dict(row=row, id=ident, cells=[shown[c][i] for c in q.columns]) for i, (row, ident) in enumerate(zip(page["\0fila"].to_list(), identifiers(page)))]
    return dict(in_wave=in_wave, total=df.height, rows=rows, values=values, more_values=bool(q.variable) and len(counts) > MAX_VALUES, unknown=unknown,
                every=df["\0fila"].to_list() if q.every else [])


def _cells(column: pl.Series, info: dict[str, Any]) -> list[str]:
    labels = dict(info["options"])
    text = info["kind"] == "text"
    return ["" if c is None else _show(labels.get(c, c), text) for c in split._codes(column).to_list()]


def _show(value: str, text: bool) -> str:
    value = reader.hide_contacts(value) if text else value
    return value if len(value) <= 90 else value[:90] + "…"
