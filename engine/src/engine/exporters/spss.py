"""Escribe un .sav con pyreadstat, de licencia Apache 2.0. No usa el módulo SPSS I/O de IBM ni necesita SPSS instalado."""

import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pyreadstat

from ..core.study import Dataset

RESERVED = {"all", "and", "by", "eq", "ge", "gt", "le", "lt", "ne", "not", "or", "to", "with"}
WEIGHT = "Peso usado en los cálculos"
GROUPS = {"nps": ("NPS_GRUPO", "Grupo de recomendación (NPS)", ("Detractor", "Neutro", "Promotor")),
          "sat": ("CSAT_GRUPO", "Grupo de satisfacción general", ("Desfavorable", "Neutro", "Favorable")),
          "ces": ("CES_GRUPO", "Grupo de esfuerzo", ("Desfavorable", "Neutro", "Favorable"))}


@dataclass
class Column:
    name: str
    label: str
    values: pl.Series
    labels: dict[Any, str] = field(default_factory=dict)
    missing: list[float] = field(default_factory=list)
    ranges: list[Sequence[float]] = field(default_factory=list)
    """Perdidos de usuario: conservan su código y SPSS no los cuenta."""


def _cut(text: str, size: int) -> str:
    """SPSS mide las etiquetas en bytes: una tilde ocupa dos."""
    return text.encode()[:size].decode(errors="ignore")


def names(wanted: list[str]) -> list[str]:
    """Nombres que SPSS admite y sin repetir. Para SPSS, «P1» y «p1» son la misma variable."""
    out: list[str] = []
    taken = set(RESERVED)
    for name in wanted:
        clean = re.sub(r"[^\w.]+", "_", name).strip("_.") or "VAR"
        clean = _cut(clean if clean[0].isalpha() else f"V_{clean}", 60).rstrip("_.")
        final, i = clean, 1
        while final.lower() in taken:
            i += 1
            final = f"{_cut(clean, 56)}_{i}"
        taken.add(final.lower())
        out.append(final)
    return out


def _missing(c: Column) -> list[Any]:
    """SPSS admite tres códigos sueltos, o un rango y un código. Si no caben, se unen los que no dejan una respuesta válida en medio."""
    marks = sorted({(float(lo), float(hi)) for lo, hi in [*c.ranges, *((x, x) for x in c.missing)]})
    joined: list[tuple[float, float]] = []
    for lo, hi in marks:
        if joined and lo <= joined[-1][1]:
            joined[-1] = joined[-1][0], max(hi, joined[-1][1])
        else:
            joined.append((lo, hi))
    if len(joined) <= 3 and all(lo == hi for lo, hi in joined):
        return [lo for lo, _ in joined]
    valid = [v for v in {*c.values.drop_nulls().to_list(), *c.labels} if not any(lo <= v <= hi for lo, hi in joined)]
    for alone in (None, 0, len(joined) - 1):
        rest = [m for i, m in enumerate(joined) if i != alone]
        single = [] if alone is None else [joined[alone]]
        if not rest or any(lo != hi for lo, hi in single):
            continue
        low, high = rest[0][0], rest[-1][1]
        if not any(low < v < high for v in valid):
            return [dict(lo=low, hi=high), *(lo for lo, _ in single)]
    raise ValueError(f"{c.name}: tiene más códigos sin respuesta de los que admite SPSS. Deje hasta tres en Mapeo.")


def _format(values: pl.Series) -> str:
    known = values.drop_nulls()
    if not len(known):
        return "F8.0"
    whole = bool((known == known.floor()).all())
    width = len(f"{int(max(abs(float(known.min())), abs(float(known.max()))))}") + 1  # type: ignore[arg-type]
    return f"F{min(40, max(8, width if whole else width + 5))}.{0 if whole else 4}"


def stack(parts: list[list[Column]]) -> list[Column]:
    """Junta las olas de un periodo. Una variable que una ola no tiene queda vacía en sus encuestas; las etiquetas son las de la ola más reciente."""
    if len(parts) == 1:
        return parts[0]
    heights = [len(p[0].values) for p in parts]
    found = [{c.name: c for c in p} for p in parts]
    out = []
    for name in dict.fromkeys(c.name for p in reversed(parts) for c in p):
        own = [f.get(name) for f in found]
        kinds = {c.values.dtype for c in own if c}
        kind = kinds.pop() if len(kinds) == 1 else pl.Float64 if all(k.is_numeric() for k in kinds) else pl.String
        if kind == pl.String:  # texto en una ola y número en otra: el número se escribe como código
            text = lambda v: v if v is None or isinstance(v, str) else f"{v:g}" if isinstance(v, float) else str(v)  # noqa: E731
            own = [c and Column(name, c.label, pl.Series([text(v) for v in c.values.to_list()], dtype=pl.String), {text(k): v for k, v in c.labels.items()}) for c in own]
        joined = Column(name, "", pl.concat([c.values.cast(kind).alias(name) if c else pl.Series(name, [None] * n, dtype=kind) for c, n in zip(own, heights)]))
        for c in own:
            if c:
                joined.label = c.label
                joined.labels |= c.labels
                joined.missing += c.missing
                joined.ranges += c.ranges
        out.append(joined)
    return out


def derived(ds: Dataset, df: pl.DataFrame, hide: Sequence[str] = ()) -> list[Column]:
    """Lo que agrega el proceso: la ola, el peso y el grupo de cada nota según los cortes del estudio."""
    out = [Column("OLA", "Ola", df["wave"].cast(pl.Float64)), Column("PESO", WEIGHT, df["weight"].cast(pl.Float64))]
    for key, (name, label, texts) in GROUPS.items():
        if key in ds.cuts and ds.variable(key):
            x, cut = df[key].to_numpy(), ds.cuts[key]
            group = np.where((x >= cut.top[0]) & (x <= cut.top[1]), 3.0, np.where((x >= cut.bottom[0]) & (x <= cut.bottom[1]), 1.0, 2.0))
            if ds.variable(key).name in hide:  # el grupo diría la nota que se ocultó
                x = np.where(df["denied"].to_numpy(), -1, x)
            out.append(Column(name, label, pl.Series(np.where(x >= 0, group, np.nan)).fill_nan(None), {i + 1.0: t for i, t in enumerate(texts)}))
    return out


def write(columns: list[Column], title: str) -> bytes:
    final = names([c.name for c in columns])
    data = pl.DataFrame([c.values.alias(n) for c, n in zip(columns, final)])
    number = [(c, n) for c, n in zip(columns, final) if c.values.dtype.is_numeric()]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "base.sav"
        pyreadstat.write_sav(
            data, str(path), file_label=_cut(title, 60), row_compress=True,
            # Si el nombre cambió, la etiqueta dice cuál era.
            column_labels={n: _cut(c.label if n == c.name else f"{c.label} [{c.name}]", 250) for c, n in zip(columns, final)},
            variable_value_labels={n: {k: _cut(v, 118) for k, v in c.labels.items()} for c, n in zip(columns, final) if c.labels},
            missing_ranges={n: m for c, n in number if (m := _missing(c))},
            variable_format={n: _format(c.values) for c, n in number} | {n: "DATE11" for c, n in zip(columns, final) if c.values.dtype == pl.Date},
            variable_measure={n: "nominal" if c.labels or c.values.dtype == pl.String else "scale" for c, n in zip(columns, final)})
        return path.read_bytes()


def indicators(content: bytes, filters: dict[str, str], minimum: int) -> dict[str, float]:
    """NPS, satisfacción y esfuerzo calculados solo con lo que dice el archivo. `filters`: variable y etiqueta."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "base.sav"
        path.write_bytes(content)
        df, meta = pyreadstat.read_sav(str(path), output_format="polars")
    for name, wanted in filters.items():
        labels = meta.variable_value_labels.get(name)
        if labels is None:
            return {}
        df = df.filter(pl.col(name).is_in([k for k, v in labels.items() if v == wanted]))
    # Las columnas del proceso van al final: si el origen trae una etiqueta igual, manda la última.
    by_label = dict(zip(meta.column_labels, df.columns))
    out: dict[str, float] = {}
    w = df[by_label[WEIGHT]].to_numpy().astype(float)
    for key, (_, label, _) in GROUPS.items():
        if label not in by_label:
            continue
        x = df[by_label[label]].cast(pl.Float64).fill_null(float("nan")).to_numpy()
        known = ~np.isnan(x)
        total = float(w[known].sum())
        if known.sum() < minimum or total <= 0:
            continue
        top, bottom = (100 * float(w[x == g].sum()) / total for g in (3, 1))
        out |= {"nps": top - bottom} if key == "nps" else {"csat": top, "net": top - bottom} if key == "sat" else {"ces": top}
    return out
