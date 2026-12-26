"""Ponderación por celdas y rim. Un peso que no converge no se puede usar."""

from dataclasses import dataclass

import numpy as np

from ..core.bases import effective_base


class WeightingError(ValueError):
    """Error de datos: se informa a la persona, no se reintenta."""


@dataclass
class WeightResult:
    weights: np.ndarray
    iterations: int
    converged: bool


def check_targets(variables: dict[str, np.ndarray], targets: dict[str, dict[str, float]]) -> None:
    for name, goal in targets.items():
        total = sum(goal.values())
        if abs(total - 100) > 0.01:
            raise WeightingError(f"Las metas de {name} suman {total:.1f}% y deben sumar 100%.")
        present = set(np.unique(variables[name]).tolist())
        for category, value in goal.items():
            if value > 0 and category not in present:
                raise WeightingError(f"{name}: la categoría «{category}» tiene meta y no tiene casos.")
        extra = present - set(goal)
        if extra:
            raise WeightingError(f"{name}: hay casos sin meta en {', '.join(sorted(map(str, extra)))}.")


def rim(variables: dict[str, np.ndarray], targets: dict[str, dict[str, float]], low: float = 0.3, high: float = 3.0,
        max_iterations: int = 200, tolerance: float = 1e-6) -> WeightResult:
    check_targets(variables, targets)
    if low >= high:
        raise WeightingError("El peso mínimo debe ser menor que el máximo.")
    n = len(next(iter(variables.values())))
    w = np.ones(n)
    masks = [(variables[v] == c, share / 100 * n) for v, goal in targets.items() for c, share in goal.items() if share > 0]
    for i in range(1, max_iterations + 1):
        previous = w.copy()
        for mask, goal in masks:
            w[mask] *= goal / w[mask].sum()
        w = np.clip(w, low, high)
        w *= n / w.sum()
        if np.max(np.abs(w - previous)) < tolerance:
            return WeightResult(w, i, bool(w.min() >= low - 1e-6 and w.max() <= high + 1e-6))
    return WeightResult(w, max_iterations, False)


def cells(cell: np.ndarray, targets: dict[str, float]) -> WeightResult:
    check_targets({"Celda": cell}, {"Celda": targets})
    n = len(cell)
    w = np.ones(n)
    for name, share in targets.items():
        mask = cell == name
        if mask.any():
            w[mask] = share / 100 * n / mask.sum()
    return WeightResult(w, 1, True)


def diagnostics(result: WeightResult) -> dict[str, float | int | bool]:
    w = result.weights
    eff = effective_base(w)
    return dict(efficiency=100 * eff / len(w), effective_base=eff, cases=len(w), minimum=float(w.min()),
                maximum=float(w.max()), iterations=result.iterations, converged=result.converged)
