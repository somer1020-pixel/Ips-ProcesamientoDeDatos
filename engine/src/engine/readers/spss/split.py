"""Separa en olas un archivo que acumula varias: por los valores de una variable o por fecha de inicio y de término."""

import calendar
import datetime as dt
import re
from collections import Counter
from typing import Any

import polars as pl
from pydantic import BaseModel

from ...core.mapping import normalize
from . import reader

MAX_VALUES = 120
WAVE_NAME = re.compile(r"\b(ola|olas|wave|medicion|mes|periodo|month|ano mes)\b")
MONTHS = {name: i + 1 for i, names in enumerate((
    "enero ene january jan", "febrero feb february", "marzo mar march", "abril abr april apr", "mayo may", "junio jun june", "julio jul july",
    "agosto ago august aug", "septiembre setiembre sep sept set september", "octubre oct october", "noviembre nov november", "diciembre dic december dec")) for name in names.split()}
NAMED = re.compile(rf"\b({'|'.join(MONTHS)})(?: de| del)? ?(20\d\d|\d\d)\b")
YEAR_FIRST = re.compile(r"(?<!\d)(20\d\d) ?(0[1-9]|1[0-2])(?!\d)")
YEAR_LAST = re.compile(r"(?<!\d)(0?[1-9]|1[0-2]) (20\d\d)(?!\d)")
DATE = re.compile(r"(?:(?P<y>20\d\d)[-/.](?P<m>\d\d?)[-/.](?P<d>\d\d?)|(?P<y8>20\d\d)(?P<m8>\d\d)(?P<d8>\d\d)|(?P<a>\d\d?)[-/.](?P<b>\d\d?)[-/.](?P<y2>20\d\d))(?:[ T].*)?")


class Selection(BaseModel):
    """Los casos del archivo que forman una ola."""

    variable: str
    date: bool = False
    values: list[str] = []
    """Códigos o textos de la variable. Una separación por fecha antigua trae meses «2026-11»."""
    first: dt.date | None = None
    last: dt.date | None = None
    """Fecha de inicio y de término, las dos incluidas."""


class Range(BaseModel):
    first: dt.date
    last: dt.date
    wave: str | None = None


class PreviewRequest(BaseModel):
    variable: str | None = None
    date: bool = False
    drop: list[int] = []
    first: dt.date | None = None
    last: dt.date | None = None
    single: bool = False
    """Una sola ola entre las dos fechas, en vez de una por mes."""
    ranges: list[Range] = []
    """Olas ya definidas: solo se cuentan sus casos."""


def month_of(text: str) -> str | None:
    """«MEDICIÓN JUNIO 2025», «2025-06», «06/2025» o «jun-25» → «202506»."""
    x = normalize(text)
    if m := NAMED.search(x):
        return f"{m[2] if len(m[2]) == 4 else '20' + m[2]}{MONTHS[m[1]]:02d}"
    if m := YEAR_FIRST.search(x):
        return m[1] + m[2]
    if m := YEAR_LAST.search(x):
        return f"{m[2]}{int(m[1]):02d}"
    return None


def without(df: pl.DataFrame, rows: list[int]) -> pl.DataFrame:
    """Quita los registros que la persona eliminó. La posición en el archivo no cambia: el archivo tampoco."""
    return df.filter(~pl.int_range(df.height, eager=True).is_in(rows)) if rows else df


def _codes(column: pl.Series) -> pl.Series:
    """Cada valor como texto, igual que en las opciones de la variable."""
    if column.dtype == pl.String:
        return column
    unique = column.unique().drop_nulls().to_list()
    return column.replace_strict({v: reader.code(v) for v in unique}, default=None, return_dtype=pl.String)


def _dates(column: pl.Series) -> pl.Series | None:
    """Cada fecha como «2026-11-30», o nada si la columna no tiene fechas. Acepta fechas escritas como texto."""
    codes = _codes(column)
    values = codes.unique().drop_nulls().to_list()
    found = {v: m for v in values if (m := DATE.fullmatch(v.strip()))}
    if not values or len(found) < .95 * len(values):
        return None
    # 03-04-2025 es 3 de abril, salvo que otra fecha de la columna muestre que el mes va primero.
    parts = [(int(m["a"]), int(m["b"])) for m in found.values() if m["a"]]
    month_first = any(b > 12 for _, b in parts) and not any(a > 12 for a, _ in parts)
    out: dict[str, str] = {}
    for v, m in found.items():
        year = m["y"] or m["y8"] or m["y2"]
        month = int(m["m"] or m["m8"] or (m["a"] if month_first else m["b"]))
        day = int(m["d"] or m["d8"] or (m["b"] if month_first else m["a"]))
        try:
            out[v] = dt.date(int(year), month, day).isoformat()
        except ValueError:
            continue
    if len(out) < .95 * len(values):
        return None
    return codes.replace_strict(out, default=None, return_dtype=pl.String)


def keys(df: pl.DataFrame, variable: str, date: bool) -> pl.Series:
    if variable not in df.columns:
        raise ValueError(f"El archivo no tiene la variable {variable}, o es un dato personal.")
    if not date:
        return _codes(df[variable])
    found = _dates(df[variable])
    if found is None:
        raise ValueError(f"{variable} no contiene fechas que se puedan leer.")
    return found


def select(df: pl.DataFrame, item: Selection) -> pl.DataFrame:
    key = keys(df, item.variable, item.date)
    if item.date and item.first and item.last:
        return df.filter(_between(key, item.first, item.last))
    return df.filter((key.str.slice(0, 7) if item.date else key).is_in(item.values).fill_null(False))


def _between(dates: pl.Series, first: dt.date, last: dt.date) -> pl.Series:
    if first > last:
        raise ValueError("La fecha de inicio debe ser anterior o igual a la de término.")
    return ((dates >= first.isoformat()) & (dates <= last.isoformat())).fill_null(False)


def _candidates(df: pl.DataFrame, meta: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_value, by_date = [], []
    for v in meta:
        name = v["name"]
        if v["personal"] or v["empty"] or name not in df.columns or "{" in name.rsplit(".", 1)[-1]:
            continue
        info = dict(name=name, label=v["label"], suggested=False)
        sample = df[name].drop_nulls().head(300)
        if v["kind"] == "date" or v["low"] is None and _dates(sample) is not None:
            if _dates(df[name]) is not None:
                by_date.append(info)
                continue
        if v["kind"] != "date" and 2 <= v.get("distinct", 0) <= MAX_VALUES:
            labels = dict(v["options"])
            read = [month_of(labels.get(x, x)) for x in _codes(df[name]).unique().drop_nulls().to_list()]
            named = bool(WAVE_NAME.search(normalize(name)) or len(v["label"]) < 60 and WAVE_NAME.search(normalize(v["label"])))
            by_value.append(info | dict(suggested=named or all(read), rank=(not all(read), not named)))
    by_value.sort(key=lambda x: x.pop("rank"))
    return by_value, by_date


def _by_date(dates: pl.Series, q: PreviewRequest) -> dict[str, Any]:
    """Olas por fecha de inicio y de término: las pedidas, una sola o una por mes con entrevistas."""
    known = dates.drop_nulls()
    low, high = (dt.date.fromisoformat(x) for x in (known.min(), known.max()))
    first, last = q.first or low, q.last or high
    ranges = q.ranges
    if not ranges:
        inside = known.filter(_between(known, first, last)).str.slice(0, 7)
        months = sorted(inside.unique().to_list())
        if q.single and months:
            usual = Counter(inside.to_list()).most_common(1)[0][0]
            ranges = [Range(first=first, last=last, wave=usual.replace("-", ""))]
        elif not q.single:
            for m in months:
                year, month = int(m[:4]), int(m[5:])
                start, end = dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])
                ranges.append(Range(first=max(start, q.first or start), last=min(end, q.last or end), wave=m.replace("-", "")))
    used = pl.Series([False] * len(dates))
    groups = []
    for r in ranges:
        mask = _between(dates, r.first, r.last)
        used = used | mask
        groups.append(dict(value="", label="", cases=int(mask.sum()), first=r.first.isoformat(), last=r.last.isoformat(), wave=r.wave, guessed=False))
    return dict(groups=groups, without=dates.null_count(), outside=len(known) - int(used.sum()), low=low.isoformat(), high=high.isoformat())


def preview(df: pl.DataFrame, meta: list[dict[str, Any]], q: PreviewRequest) -> dict[str, Any]:
    """Variables que pueden separar el archivo y las olas que daría la elegida. No cambia nada."""
    by_value, by_date = _candidates(df, meta)
    df = without(df, q.drop)
    variable, date = q.variable, q.date
    offered = by_date if date else by_value
    if variable is not None and variable not in {v["name"] for v in offered}:
        raise ValueError(f"{variable} no sirve para separar: es un dato personal, está vacía o tiene demasiados valores distintos.")
    if variable is None and offered:
        variable = offered[0]["name"]
    out: dict[str, Any] = dict(cases=df.height, by_value=by_value, by_date=by_date, variable=variable, date=date, groups=[], without=0)
    if variable is None:
        return out
    if date:
        return out | _by_date(keys(df, variable, True), q)
    key = keys(df, variable, False)
    # La fecha de las entrevistas ayuda a revisar, y propone el mes cuando el valor no lo dice.
    clock = by_date[0]["name"] if by_date else None
    months = _dates(df[clock]).str.slice(0, 7).to_list() if clock else [None] * df.height
    seen: dict[str, Counter[str]] = {}
    for k, m in zip(key.to_list(), months):
        if k is None:
            out["without"] += 1
            continue
        c = seen.setdefault(k, Counter())
        c["cases"] += 1
        if m:
            c[m] += 1
    labels = dict(next(v["options"] for v in meta if v["name"] == variable))
    for k, c in seen.items():
        cases = c.pop("cases")
        text = labels.get(k, k)
        wave = month_of(text)
        usual = max(sorted(c), key=c.__getitem__) if c else ""
        guessed = wave is None and bool(c) and c[usual] >= .8 * cases  # «6» puede ser junio de varios años: no se adivina
        if guessed:
            wave = usual.replace("-", "")
        out["groups"].append(dict(value=k, label=text, cases=cases, first=min(c, default=None), last=max(c, default=None), wave=wave, guessed=guessed))
    out["groups"].sort(key=lambda g: (g["wave"] or "999999", g["label"]))
    return out
