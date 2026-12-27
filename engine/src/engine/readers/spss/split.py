"""Separa en olas un archivo que acumula varias: por los valores de una variable o por el mes de una fecha."""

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
    values: list[str]
    """Códigos o textos de la variable; si es una fecha, meses «2026-11»."""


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


def _codes(column: pl.Series) -> pl.Series:
    """Cada valor como texto, igual que en las opciones de la variable."""
    if column.dtype == pl.String:
        return column
    unique = column.unique().drop_nulls().to_list()
    return column.replace_strict({v: reader.code(v) for v in unique}, default=None, return_dtype=pl.String)


def _months(column: pl.Series) -> pl.Series | None:
    """Mes de cada fecha, o nada si la columna no tiene fechas. Acepta fechas escritas como texto."""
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
        if 1 <= month <= 12 and 1 <= day <= 31:
            out[v] = f"{year}-{month:02d}"
    if len(out) < .95 * len(values):
        return None
    return codes.replace_strict(out, default=None, return_dtype=pl.String)


def keys(df: pl.DataFrame, variable: str, date: bool) -> pl.Series:
    if variable not in df.columns:
        raise ValueError(f"El archivo no tiene la variable {variable}, o es un dato personal.")
    if not date:
        return _codes(df[variable])
    found = _months(df[variable])
    if found is None:
        raise ValueError(f"{variable} no contiene fechas que se puedan leer.")
    return found


def select(df: pl.DataFrame, item: Selection) -> pl.DataFrame:
    return df.filter(keys(df, item.variable, item.date).is_in(item.values).fill_null(False))


def _candidates(df: pl.DataFrame, meta: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_value, by_date = [], []
    for v in meta:
        name = v["name"]
        if v["personal"] or v["empty"] or name not in df.columns or "{" in name.rsplit(".", 1)[-1]:
            continue
        info = dict(name=name, label=v["label"], suggested=False)
        sample = df[name].drop_nulls().head(300)
        if v["kind"] == "date" or v["low"] is None and _months(sample) is not None:
            if _months(df[name]) is not None:
                by_date.append(info)
                continue
        if v["kind"] != "date" and 2 <= v.get("distinct", 0) <= MAX_VALUES:
            labels = dict(v["options"])
            read = [month_of(labels.get(x, x)) for x in _codes(df[name]).unique().drop_nulls().to_list()]
            named = bool(WAVE_NAME.search(normalize(name)) or len(v["label"]) < 60 and WAVE_NAME.search(normalize(v["label"])))
            by_value.append(info | dict(suggested=named or all(read), rank=(not all(read), not named)))
    by_value.sort(key=lambda x: x.pop("rank"))
    return by_value, by_date


def preview(df: pl.DataFrame, meta: list[dict[str, Any]], variable: str | None, date: bool) -> dict[str, Any]:
    """Variables que pueden separar el archivo y las olas que daría la elegida. No cambia nada."""
    by_value, by_date = _candidates(df, meta)
    offered = by_date if date else by_value
    if variable is not None and variable not in {v["name"] for v in offered}:
        raise ValueError(f"{variable} no sirve para separar: es un dato personal, está vacía o tiene demasiados valores distintos.")
    if variable is None and offered:
        variable = offered[0]["name"]
    out: dict[str, Any] = dict(cases=df.height, by_value=by_value, by_date=by_date, variable=variable, date=date, groups=[], without=0)
    if variable is None:
        return out
    key = keys(df, variable, date)
    # La fecha de las entrevistas ayuda a revisar, y propone el mes cuando el valor no lo dice.
    clock = variable if date else by_date[0]["name"] if by_date else None
    months = _months(df[clock]).to_list() if clock else [None] * df.height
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
        wave = k.replace("-", "") if date else month_of(text)
        usual = max(sorted(c), key=c.__getitem__) if c else ""
        guessed = wave is None and bool(c) and c[usual] >= .8 * cases  # «6» puede ser junio de varios años: no se adivina
        if guessed:
            wave = usual.replace("-", "")
        out["groups"].append(dict(value=k, label=text, cases=cases, first=min(c, default=None), last=max(c, default=None), wave=wave, guessed=guessed))
    out["groups"].sort(key=lambda g: (g["wave"] or "999999", g["label"]))
    out["clock"] = clock
    return out
