"""Importancia de atributos. Muestra asociación, no causa."""

from itertools import combinations
from math import factorial

import numpy as np


def prepare(y: np.ndarray, x: np.ndarray, missing: str) -> tuple[np.ndarray, np.ndarray, int]:
    """Devuelve y, x y casos excluidos. La dependiente nunca se imputa."""
    if missing == "mean":
        x = np.where(np.isnan(x), np.nanmean(x, axis=0), x)
    keep = ~np.isnan(y) & ~np.isnan(x).any(axis=1)
    return y[keep], x[keep], int((~keep).sum())


def r_squared(corr: np.ndarray, subset: tuple[int, ...]) -> float:
    if not subset:
        return 0.0
    idx = [i + 1 for i in subset]
    rxy = corr[idx, 0]
    return float(rxy @ np.linalg.solve(corr[np.ix_(idx, idx)], rxy))


def shapley(corr: np.ndarray) -> np.ndarray:
    """Reparto exacto de R². La suma es el R² del modelo completo."""
    k = corr.shape[0] - 1
    r2 = {s: r_squared(corr, s) for size in range(k + 1) for s in combinations(range(k), size)}
    out = np.zeros(k)
    for j in range(k):
        for s in r2:
            if j not in s:
                share = factorial(len(s)) * factorial(k - len(s) - 1) / factorial(k)
                out[j] += share * (r2[tuple(sorted((*s, j)))] - r2[s])
    return out


def johnson(corr: np.ndarray) -> np.ndarray:
    values, vectors = np.linalg.eigh(corr[1:, 1:])
    root = vectors @ np.diag(np.sqrt(values)) @ vectors.T
    return (root**2) @ (np.linalg.solve(root, corr[1:, 0]) ** 2)


def analyze(y: np.ndarray, x: np.ndarray, missing: str = "listwise") -> dict:
    yy, xx, excluded = prepare(y, x, missing)
    if len(yy) <= x.shape[1] + 1 or np.std(yy) == 0 or np.any(np.std(xx, axis=0) == 0):
        raise ValueError("No hay casos o variación suficientes para calcular los drivers.")
    corr = np.corrcoef(np.column_stack([yy, xx]), rowvar=False)
    inverse = np.linalg.inv(corr[1:, 1:])
    r2 = r_squared(corr, tuple(range(x.shape[1])))
    return dict(used=len(yy), total=len(y), excluded=excluded, r2=r2, correlation=corr[1:, 0], beta=inverse @ corr[1:, 0],
                shapley=shapley(corr) / r2 * 100, johnson=johnson(corr) / r2 * 100, vif=np.diag(inverse))
