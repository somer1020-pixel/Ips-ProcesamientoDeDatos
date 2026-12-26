"""Bases y supresión. Un resultado oculto no lleva el valor en ninguna parte."""

from typing import Any

import numpy as np

from .rules import Rules


def effective_base(weights: np.ndarray) -> float:
    """(Σ pesos)² / Σ pesos²."""
    squares = float(np.sum(weights**2))
    return float(np.sum(weights)) ** 2 / squares if squares > 0 else 0.0


def publish(n: int, rules: Rules, **values: Any) -> dict[str, Any]:
    """Aplica la base mínima, siempre con casos sin ponderar."""
    if n < rules.min_base:
        return {"n": int(n), "suppressed": True, "low_base": False}
    return {"n": int(n), "suppressed": False, "low_base": n < rules.warn_base, **values}
