"""Pruebas de dos colas con base efectiva. La variante exacta se fija al comparar con tablas de referencia."""

import math

from scipy import stats


def _two_sided_z(diff: float, variance: float) -> float:
    if variance <= 0:
        return 1.0 if diff == 0 else 0.0
    return float(2 * stats.norm.sf(abs(diff) / math.sqrt(variance)))


def proportions(p1: float, n1: float, p2: float, n2: float) -> float:
    """Prueba z con proporción combinada."""
    if n1 <= 0 or n2 <= 0:
        return 1.0
    pooled = (p1 * n1 + p2 * n2) / (n1 + n2)
    return _two_sided_z(p1 - p2, pooled * (1 - pooled) * (1 / n1 + 1 / n2))


def net_variance(promoters: float, detractors: float) -> float:
    """p + d − (p − d)²."""
    return promoters + detractors - (promoters - detractors) ** 2


def nets(p1: float, d1: float, n1: float, p2: float, d2: float, n2: float) -> float:
    if n1 <= 0 or n2 <= 0:
        return 1.0
    return _two_sided_z((p1 - d1) - (p2 - d2), net_variance(p1, d1) / n1 + net_variance(p2, d2) / n2)


def means(m1: float, v1: float, n1: float, m2: float, v2: float, n2: float) -> float:
    """Prueba t con varianzas separadas (Welch)."""
    if n1 <= 1 or n2 <= 1:
        return 1.0
    a, b = v1 / n1, v2 / n2
    if a + b <= 0:
        return 1.0 if m1 == m2 else 0.0
    df = (a + b) ** 2 / (a**2 / (n1 - 1) + b**2 / (n2 - 1))
    return float(2 * stats.t.sf(abs(m1 - m2) / math.sqrt(a + b), df))


def level(p_value: float) -> int:
    """95, 90 o 0 (sin diferencia significativa)."""
    return 95 if p_value < 0.05 else 90 if p_value < 0.10 else 0
