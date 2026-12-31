"""Busca registros de una ola o de un archivo, para verlos o eliminarlos del cálculo, y describe sus variables. Quien no autoriza compartir sus datos aparece con las variables elegidas ocultas."""

from typing import Any

import polars as pl
from pydantic import BaseModel

from . import split
from .consent import HIDDEN, Consent, cover

EMPTY = "(vacío)"
MAX_VALUES = 60


class Scope(BaseModel):
    select: split.Selection | None = None
    drop: list[int] = []
    """Registros ya eliminados: no se muestran, salvo que se pidan en `only`."""
    consent: Consent | None = None


class RecordsRequest(Scope):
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
    codes: bool = False
    """Muestra los códigos del archivo en vez de las etiquetas."""
    most: int = MAX_VALUES
    """Cuántos valores distintos se devuelven."""


def _covered(df: pl.DataFrame, meta: dict[str, dict[str, Any]], q: Scope) -> tuple[pl.DataFrame, list[str]]:
    if q.consent is None:
        return df.with_columns(pl.lit(False).alias("\0oculto")), []
    denied, columns = q.consent.denied(df, meta), q.consent.columns(df)
    return cover(df, columns, denied).with_columns(denied.alias("\0oculto")), columns


def describe(df: pl.DataFrame, meta: dict[str, dict[str, Any]], q: Scope) -> dict[str, Any]:
    """Cada variable con sus respuestas. """
    df, _ = _covered(df, meta, q)
    df = split.without(df, q.drop)
    if q.select is not None:
        df = split.select(df, q.select)
    variables = []
    for name, v in meta.items():
        out = dict(name=name, label=v["label"], kind=v["kind"], options=len(v["options"]), personal=v["personal"] or name not in df.columns, answered=0, distinct=0, low=None, high=None, mean=None)
        if not out["personal"]:
            column = df[name].drop_nulls()
            out |= dict(answered=len(column), distinct=column.n_unique())
            # El promedio de un código de categoría no dice nada.
            if len(column) and column.dtype.is_numeric() and not v["options"]:
                out |= dict(low=float(column.min()), high=float(column.max()), mean=float(column.mean()))
        variables.append(out)
    return dict(cases=df.height, variables=variables)


def find(df: pl.DataFrame, meta: dict[str, dict[str, Any]], q: RecordsRequest) -> dict[str, Any]:
    df, covered = _covered(df, meta, q)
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
            raise ValueError(f"El archivo no tiene la variable {name}.")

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
        if q.variable in covered:
            key = pl.select(pl.when(df["\0oculto"]).then(pl.lit(HIDDEN)).otherwise(key)).to_series()
        counts = sorted(key.value_counts().iter_rows(), key=lambda x: (x[0] == EMPTY, -x[1], x[0]))
        values = [dict(value=v, label=_show(labels.get(v, v)), cases=n) for v, n in counts[:q.most]]
        if q.value is not None:
            df = df.filter(key == q.value)
    page = df.slice(max(0, q.offset), max(0, min(q.limit, 5000)))
    shown = {c: _cells(page[c], meta[c], q.codes, page["\0oculto"] if c in covered else None) for c in q.columns}
    rows = [dict(row=row, id=ident, cells=[shown[c][i] for c in q.columns]) for i, (row, ident) in enumerate(zip(page["\0fila"].to_list(), identifiers(page)))]
    return dict(in_wave=in_wave, total=df.height, rows=rows, values=values, more_values=bool(q.variable) and len(counts) > q.most, unknown=unknown,
                every=df["\0fila"].to_list() if q.every else [])


def _cells(column: pl.Series, info: dict[str, Any], codes: bool, hidden: pl.Series | None = None) -> list[str]:
    labels = {} if codes else dict(info["options"])
    no = hidden.to_list() if hidden is not None else [False] * len(column)
    return [HIDDEN if h else "" if c is None else _show(labels.get(c, c)) for c, h in zip(split._codes(column).to_list(), no)]


def _show(value: str) -> str:
    return value if len(value) <= 90 else value[:90] + "…"
