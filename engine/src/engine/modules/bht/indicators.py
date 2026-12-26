"""Indicadores BHT sobre la tabla encuestado por marca. Una marca no preguntada no tiene filas."""

from typing import Any

import numpy as np
import polars as pl

from ...core.bases import publish
from ...core.measures import share
from ...core.rules import Rules

STAGES = [("aware", "Conocimiento"), ("consider", "Consideración"), ("trial", "Prueba"), ("usage", "Uso"), ("pref", "Preferencia")]


def with_totals(brand: pl.DataFrame) -> pl.DataFrame:
    """El espontáneo incluye Top of Mind. El total cuenta una vez a cada persona."""
    spont = pl.col("tom") | pl.col("spont")
    return brand.with_columns(spont.alias("spont"), (spont | pl.col("aided")).alias("aware"), (pl.col("ad_spont") | pl.col("ad_aided")).alias("ad_total"))


def rate(df: pl.DataFrame, column: str) -> float:
    return 100 * share(df[column].to_numpy(), df["weight"].to_numpy())


def metrics(df: pl.DataFrame, columns: list[str], rules: Rules) -> dict[str, Any]:
    return publish(df.height, rules, **({c: rate(df, c) for c in columns} if df.height else {}))


def awareness(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    return metrics(df, ["tom", "spont", "aided", "aware"], rules)


def funnel(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    base = metrics(df, [c for c, _ in STAGES], rules)
    if base["suppressed"]:
        return base
    stages, previous = [], None
    for column, name in STAGES:
        value = base[column]
        conversion = None if not previous else 100 * value / previous
        stages.append(dict(name=name, value=value, conversion=conversion, exceeds=conversion is not None and conversion > 100 + 1e-9))
        previous = value
    return dict(n=base["n"], suppressed=False, low_base=base["low_base"], stages=stages)


def advertising(df: pl.DataFrame, rules: Rules) -> dict[str, Any]:
    out = metrics(df, ["ad_spont", "ad_aided", "ad_total"], rules)
    recall = df.filter(pl.col("ad_total"))
    out["attribution"] = publish(recall.height, rules, value=rate(recall, "attributed") if recall.height else 0.0)
    return out


def image_profile(observed: np.ndarray) -> np.ndarray:
    """Observado menos esperado = fila × columna / total. Supuesto del diseño, por confirmar."""
    total = observed.sum()
    if total <= 0:
        return np.zeros_like(observed)
    return observed - np.outer(observed.sum(axis=1), observed.sum(axis=0)) / total
