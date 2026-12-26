"""Forma común de un estudio, sintético o real. Los módulos calculan sobre estas columnas y no conocen el origen."""

from dataclasses import dataclass, field

import polars as pl


@dataclass(frozen=True)
class Cut:
    """Escala y cortes. Solo 1 a 7 y 0 a 10 vienen dados; en otras escalas los escribe la persona."""
    low: int
    high: int
    top: tuple[int, int]
    bottom: tuple[int, int] | None = None

    @staticmethod
    def text(pair: tuple[int, int] | None) -> str:
        return "" if pair is None else str(pair[0]) if pair[0] == pair[1] else f"{pair[0]}-{pair[1]}"


SCALE7 = Cut(1, 7, (6, 7), (1, 4))
SCALE_NPS = Cut(0, 10, (9, 10), (0, 6))


@dataclass(frozen=True)
class Attribute:
    column: str
    name: str
    source: str
    cut: Cut = SCALE7


@dataclass(frozen=True)
class Variable:
    name: str
    label: str
    column: str
    kind: str = "num"
    top_label: str = ""


@dataclass
class Dataset:
    key: str
    module: str
    waves: list[str]
    responses: pl.DataFrame
    brand: pl.DataFrame | None = None
    synthetic: bool = True
    cuts: dict[str, Cut] = field(default_factory=lambda: {"sat": SCALE7, "nps": SCALE_NPS, "ces": SCALE7})
    attributes: list[Attribute] = field(default_factory=list)
    options: dict[str, list[str]] = field(default_factory=dict)
    """Categorías de cada columna de clasificación, en el orden del cuestionario."""
    variables: list[Variable] = field(default_factory=list)
    has_text: bool = True
    has_weight: bool = True

    def variable(self, column: str) -> Variable | None:
        return next((v for v in self.variables if v.column == column), None)
