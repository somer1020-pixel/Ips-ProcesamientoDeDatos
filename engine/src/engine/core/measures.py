"""Medidas ponderadas comunes a los módulos. Solo entran respuestas válidas."""

from typing import Any

import numpy as np
import polars as pl

from .bases import effective_base, publish
from .rules import Rules
from .states import answered


def valid(df: pl.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    x, w = df[column].to_numpy(), df["weight"].to_numpy()
    keep = answered(x)
    return x[keep], w[keep]


def share(mask: np.ndarray, weights: np.ndarray) -> float:
    """Proporción ponderada entre 0 y 1."""
    total = float(weights.sum())
    return float(weights[mask].sum()) / total if total > 0 else 0.0


def boxes(df: pl.DataFrame, column: str, top: tuple[int, int], bottom: tuple[int, int] | None, rules: Rules) -> dict[str, Any]:
    """Caja superior, inferior, neto y media, en puntos de 0 a 100."""
    x, w = valid(df, column)
    if len(x) == 0:
        return publish(0, rules)
    p = share((x >= top[0]) & (x <= top[1]), w)
    d = share((x >= bottom[0]) & (x <= bottom[1]), w) if bottom else 0.0
    return publish(len(x), rules, top=100 * p, bottom=100 * d, net=100 * (p - d), mean=float(np.average(x, weights=w)),
                   effective=effective_base(w))
