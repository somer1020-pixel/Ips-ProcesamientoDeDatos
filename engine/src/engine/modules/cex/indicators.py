"""Indicadores CEX. NPS y satisfacción neta son definiciones dadas; CSAT y CES están por confirmar."""

from typing import Any

import numpy as np
import polars as pl

from ...core.bases import publish
from ...core.measures import boxes, valid
from ...core.rules import Rules
from ...core.study import SCALE7, SCALE_NPS, Attribute, Cut
from ...techniques import significance as sig

Cuts = dict[str, Cut]
STANDARD: Cuts = {"sat": SCALE7, "nps": SCALE_NPS, "ces": SCALE7}


def nps(df: pl.DataFrame, rules: Rules, cut: Cut = SCALE_NPS) -> dict[str, Any]:
    return boxes(df, "nps", cut.top, cut.bottom, rules)


def satisfaction(df: pl.DataFrame, rules: Rules, cut: Cut = SCALE7) -> dict[str, Any]:
    return boxes(df, "sat", cut.top, cut.bottom, rules)


def effort(df: pl.DataFrame, rules: Rules, cut: Cut = SCALE7) -> dict[str, Any]:
    return boxes(df, "ces", cut.top, None, rules)


def delta(now: dict, before: dict | None, field: str) -> dict[str, Any] | None:
    """Diferencia con la referencia, solo si ambos valores se pueden mostrar."""
    if before is None or now["suppressed"] or before["suppressed"]:
        return None
    if field == "net":
        p = sig.nets(now["top"] / 100, now["bottom"] / 100, now["effective"], before["top"] / 100, before["bottom"] / 100, before["effective"])
    else:
        p = sig.proportions(now["top"] / 100, now["effective"], before["top"] / 100, before["effective"])
    return dict(difference=now[field] - before[field], level=sig.level(p))


def cards(df: pl.DataFrame, reference: pl.DataFrame | None, rules: Rules, cuts: Cuts = STANDARD) -> dict[str, Any]:
    """Un indicador sin variable asociada no aparece: no es lo mismo que una base insuficiente."""
    out = {}
    for key, fn, field, column in [("nps", nps, "net", "nps"), ("csat", satisfaction, "top", "sat"), ("net", satisfaction, "net", "sat"), ("ces", effort, "top", "ces")]:
        if column not in cuts:
            continue
        now = fn(df, rules, cuts[column])
        out[key] = {**now, "delta": delta(now, fn(reference, rules, cuts[column]) if reference is not None else None, field)}
    return out


def attributes(df: pl.DataFrame, rules: Rules, items: list[Attribute]) -> list[dict[str, Any]]:
    return [dict(name=a.name, **boxes(df, a.column, a.cut.top, None, rules)) for a in items]


def journey(df: pl.DataFrame, column: str, options: list[str], rules: Rules, cuts: Cuts = STANDARD) -> list[dict[str, Any]]:
    hidden = {"suppressed": True}
    total = satisfaction(df, rules, cuts["sat"]) if "sat" in cuts else hidden
    out = []
    for option in options:
        part = df.filter(pl.col(column) == option)
        s = satisfaction(part, rules, cuts["sat"]) if "sat" in cuts else hidden
        r = nps(part, rules, cuts["nps"]) if "nps" in cuts else hidden
        extra = {} if s["suppressed"] or total["suppressed"] else dict(top=s["top"], gap=s["top"] - total["top"])
        extra |= {} if r["suppressed"] else dict(nps=r["net"])
        out.append(dict(name=option, **publish(part.height, rules, **extra)))
    return out


def driver_matrix(df: pl.DataFrame, items: list[Attribute]) -> tuple[np.ndarray, np.ndarray]:
    clean = lambda c: np.where(df[c].to_numpy() < 0, np.nan, df[c].to_numpy()).astype(float)  # noqa: E731
    return clean("sat"), np.column_stack([clean(a.column) for a in items])


__all__ = ["attributes", "cards", "driver_matrix", "effort", "journey", "nps", "satisfaction", "valid"]
