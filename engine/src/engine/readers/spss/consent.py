"""Autorización para compartir datos: qué registros no autorizan y qué variables se ocultan solo en ellos. Los cálculos agregados no cambian."""

from typing import Any

import polars as pl
from pydantic import BaseModel, Field

from . import reader

EMPTY = ""
HIDDEN = "No autoriza"


class Consent(BaseModel):
    variable: str
    values: list[str] = Field(min_length=1)
    """Códigos que significan «no autoriza». Vacío: sin respuesta, «no sabe» o una respuesta que no está en la lista."""
    hide: list[str] = Field(min_length=1)
    renamed: dict[str, str] = {}
    """Nombre en el estudio → nombre en otra ola. Solo al consultar un archivo directamente."""

    def denied(self, df: pl.DataFrame, meta: dict[str, dict[str, Any]]) -> pl.Series:
        """Verdadero en los registros que no autorizan. Una ola sin la pregunta cuenta como sin respuesta."""
        name = self.variable if self.variable in df.columns else self.renamed.get(self.variable, self.variable)
        if name not in df.columns:
            return pl.Series([EMPTY in self.values] * df.height, dtype=pl.Boolean)
        known = {code for code, _ in meta[name]["options"]}
        codes = [None if v is None else reader.code(v) for v in df[name].to_list()]
        return pl.Series([(c if c in known else EMPTY) in self.values for c in codes], dtype=pl.Boolean)

    def columns(self, df: pl.DataFrame) -> list[str]:
        return [c for c in df.columns if c in {*self.hide, *(self.renamed[h] for h in self.hide if h in self.renamed)}]


def cover(df: pl.DataFrame, columns: list[str], denied: pl.Series) -> pl.DataFrame:
    return df.with_columns(pl.when(~denied).then(pl.col(c)).alias(c) for c in columns) if columns else df
