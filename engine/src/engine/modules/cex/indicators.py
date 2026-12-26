"""Indicadores CEX. NPS y satisfacción neta son definiciones dadas; CSAT y CES están por confirmar."""

from typing import Any

import numpy as np
import polars as pl

from ...core.bases import publish
from ...core.measures import boxes, valid
from ...core.rules import Rules
from ...techniques import significance as sig

ATTRIBUTE_COLUMNS = [f"attr{i}" for i in range(1, 7)]
ATTRIBUTE_NAMES = ["Tiempo de espera", "Amabilidad del personal", "Claridad de la información", "Resolución en primera visita",
                   "Comodidad del lugar", "Disponibilidad de puntos de atención"]


def nps(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    return boxes(df, "nps", (9, 10), (0, 6), rules)


def satisfaction(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    return boxes(df, "sat", (6, 7), (1, 4), rules)


def effort(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    return boxes(df, "ces", (6, 7), None, rules)


def delta(now: dict, before: dict | None, field: str) -> dict[str, Any] | None:
    """Diferencia con la referencia, solo si ambos valores se pueden mostrar."""
    if before is None or now["suppressed"] or before["suppressed"]:
        return None
    if field == "net":
        p = sig.nets(now["top"] / 100, now["bottom"] / 100, now["effective"], before["top"] / 100, before["bottom"] / 100, before["effective"])
    else:
        p = sig.proportions(now["top"] / 100, now["effective"], before["top"] / 100, before["effective"])
    return dict(difference=now[field] - before[field], level=sig.level(p))


def cards(df: pl.DataFrame, reference: pl.DataFrame | None, rules: Rules) -> dict[str, Any]:
    out = {}
    for key, fn, field in [("nps", nps, "net"), ("csat", satisfaction, "top"), ("net", satisfaction, "net"), ("ces", effort, "top")]:
        now = fn(df, rules)
        out[key] = {**now, "delta": delta(now, fn(reference, rules) if reference is not None else None, field)}
    return out


def attributes(df: pl.DataFrame, rules: Rules) -> list[dict[str, Any]]:
    return [dict(name=n, **boxes(df, c, (6, 7), None, rules)) for c, n in zip(ATTRIBUTE_COLUMNS, ATTRIBUTE_NAMES)]


def journey(df: pl.DataFrame, column: str, options: list[str], rules: Rules) -> list[dict[str, Any]]:
    total = satisfaction(df, rules)
    out = []
    for option in options:
        part = df.filter(pl.col(column) == option)
        s, r = satisfaction(part, rules), nps(part, rules)
        extra = {} if s["suppressed"] or r["suppressed"] or total["suppressed"] else dict(top=s["top"], gap=s["top"] - total["top"], nps=r["net"])
        out.append(dict(name=option, **publish(part.height, rules, **extra)))
    return out


def driver_matrix(df: pl.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    clean = lambda c: np.where(df[c].to_numpy() < 0, np.nan, df[c].to_numpy()).astype(float)  # noqa: E731
    return clean("sat"), np.column_stack([clean(c) for c in ATTRIBUTE_COLUMNS])


__all__ = ["attributes", "cards", "driver_matrix", "effort", "journey", "nps", "satisfaction", "valid"]
