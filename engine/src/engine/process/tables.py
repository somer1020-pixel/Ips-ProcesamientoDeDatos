"""Tablas de un proceso: total y cortes por columna, notas agrupadas, temas de las preguntas codificadas y todas las bases, sin pruebas ni datos ocultos."""

from typing import Any

import numpy as np
import polars as pl

from ..core.bases import effective_base
from ..core.study import Cut
from .questions import Question


def _between(pair: tuple[int, int], word: str = " a ") -> str:
    return str(pair[0]) if pair[0] == pair[1] else f"{pair[0]}{word}{pair[1]}"


def _net(cut: Cut) -> str:
    top = "+".join(str(i) for i in range(cut.top[0], cut.top[1] + 1))
    return f"({top}) - ({_between(cut.bottom, 'a')})"  # type: ignore[arg-type]


def _lines(q: Question, x: pl.Series, themes: dict[str, str]) -> list[tuple[str, str, Any]]:
    """Rótulo, tipo y a quién cuenta. Neto: favorables y desfavorables."""
    if q.kind == "scale":
        v = x.to_numpy().astype(float)
        out: list[tuple[str, str, Any]] = [(str(i), "share", v == i) for i in sorted(x.drop_nulls().unique().to_list())]
        if q.cut and q.cut.bottom:
            c = q.cut
            top, bottom = (v >= c.top[0]) & (v <= c.top[1]), (v >= c.bottom[0]) & (v <= c.bottom[1])
            nps = (c.low, c.high) == (0, 10)
            out += [(f"{'NPS' if nps else 'Sat Neta'} {_net(c)}", "net", (top, bottom)), (f"Notas {_between(c.top)}", "share", top)]
            if c.top[0] - c.bottom[1] > 1:
                middle = (c.bottom[1] + 1, c.top[0] - 1)
                out.append((f"Notas {_between(middle)}", "share", (v >= middle[0]) & (v <= middle[1])))
            out.append((f"Notas {_between(c.bottom)}", "share", bottom))
        return [*out, ("Media", "mean", v), ("Desviación típica", "sd", v)]
    if q.kind == "single":
        return [(o, "share", (x == o).fill_null(False).to_numpy()) for o in q.options]
    hit = {o: x.list.contains(o).fill_null(False).to_numpy() for o in q.options}
    out = []
    for theme in sorted({themes[o] for o in q.options if o in themes}):
        inside = [o for o in q.options if themes.get(o) == theme]
        out.append((theme, "theme", np.any([hit[o] for o in inside], axis=0)))
        out += [(o, "share", hit[o]) for o in inside]
    return out + [(o, "share", hit[o]) for o in q.options if o not in themes]


def build(df: pl.DataFrame, q: Question, banners: list[tuple[Question, bool]], themes: dict[str, str]) -> dict[str, Any] | None:
    """`df` ya está filtrado. Las filas y columnas sin nadie no se muestran. Sin casos no hay tabla."""
    x = df[q.id]
    base = x.is_not_null().to_numpy()
    if not base.any():
        return None
    w = df["weight"].to_numpy().astype(float)
    columns: list[tuple[str, str, np.ndarray]] = [("Total", "Total", base)]
    for b, own_base in banners:
        values = df[b.id].cast(pl.String)
        if own_base:
            columns.append((b.label, "Base", base & values.is_not_null().to_numpy()))
        options = b.options or [str(i) for i in sorted(df[b.id].drop_nulls().unique().to_list())]
        columns += [(b.label, o, base & (values == o).fill_null(False).to_numpy()) for o in options]
    columns = [c for c in columns if c[2].any()]

    def value(kind: str, who: Any, inside: np.ndarray) -> float | None:
        k = w[inside]
        total = k.sum()
        if total <= 0:
            return None
        if kind == "net":
            return float(100 * (k[who[0][inside]].sum() - k[who[1][inside]].sum()) / total)
        if kind in ("mean", "sd"):
            v = who[inside]
            mean = float(np.average(v, weights=k))
            if kind == "mean":
                return mean
            eff = effective_base(k)
            return float(np.sqrt(np.average((v - mean) ** 2, weights=k) * eff / (eff - 1))) if eff > 1 else None
        return float(100 * k[who[inside]].sum() / total)

    rows = []
    for label, kind, who in _lines(q, x, themes):
        if kind in ("share", "theme") and not (who & base).any():
            continue
        rows.append(dict(label=label, kind=kind, values=[value(kind, who, c[2]) for c in columns]))
    weighted = not np.allclose(w, 1)
    return dict(question=q.id, title=q.title, base_label="Base" if q.kind == "scale" else "Base Total", rows=rows, columns=[
        dict(group=g, label=o, n=int(m.sum()), weighted=float(w[m].sum()) if weighted else None) for g, o, m in columns])
