"""Controles de una ola recibida. Solo «blocking» impide seguir."""

from typing import Any

import polars as pl

from .states import NO_ANSWER

PII = ("NOMBRE", "TELEFONO", "EMAIL")


def miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def validate(df: pl.DataFrame, variables: list[dict[str, Any]], wave: str, previous: int | None, duplicates_resolved: bool) -> dict[str, Any]:
    checks: list[dict[str, str]] = []

    def add(name: str, result: str, severity: str = "ok") -> None:
        checks.append(dict(name=name, result=result, severity=severity))

    def listing(items: list[str]) -> str:
        return " y ".join([", ".join(items[:-1]), items[-1]]) if len(items) > 1 else items[0]

    unique = df["ID"].n_unique()
    add("Casos", f"{miles(df.height)} leídos, {miles(unique)} únicos")
    empty_ids = df.filter(pl.col("ID").is_null() | (pl.col("ID") == "")).height
    add("ID vacío", f"{empty_ids} casos", "blocking" if empty_ids else "ok")
    duplicated = sorted(df.filter(pl.col("ID").is_duplicated())["ID"].unique().to_list())
    if not duplicated:
        add("ID duplicados", "0 registros")
    elif duplicates_resolved:
        add("ID duplicados", f"{len(duplicated)} resueltos: se conserva el primer registro", "ok")
    else:
        add("ID duplicados", f"{len(duplicated)} registros: {listing(duplicated)}", "blocking")

    ranged = [v for v in variables if v["low"] is not None]
    unlabeled = [(v["name"], df.filter((pl.col(v["name"]) > v["high"])).height) for v in ranged]
    bad = [f"{name}: {count} casos con un código sin etiqueta" for name, count in unlabeled if count]
    add("Valores sin etiqueta", "; ".join(bad) if bad else "0 casos", "warning" if bad else "ok")
    low = sum(df.filter((pl.col(v["name"]) >= 0) & (pl.col(v["name"]) < v["low"])).height for v in ranged)
    add("Valores fuera de rango", f"{low} casos", "warning" if low else "ok")
    empty = [c for c in df.columns if df[c].null_count() == df.height]
    add("Variables vacías", f"{listing(empty)} sin respuestas" if empty else "Ninguna", "warning" if empty else "ok")
    month = f"{wave[:4]}-{wave[4:]}"
    outside = df.filter(~pl.col("FECHA").str.starts_with(month)).height
    add("Fechas fuera de la ola", f"{outside} entrevistas fuera de {month}" if outside else "0 casos", "warning" if outside else "ok")
    add("Datos personales", f"{listing([c for c in PII if c in df.columns])} con acceso restringido")
    if previous:
        change = 100 * (unique - previous) / previous
        add("Diferencias con la ola anterior", f"Casos: {miles(unique)} frente a {miles(previous)}", "warning" if abs(change) > 10 else "ok")
    missing = sum(df.filter(pl.col(v["name"]) == NO_ANSWER).height for v in ranged)
    reading = [dict(name="Variables", value=df.width), dict(name="Fechas", value=1),
               dict(name="Sets de respuesta múltiple", value=len({c.split("_")[0] for c in df.columns if c.startswith("P7_")})),
               dict(name="Textos abiertos", value=sum(v["kind"] == "text" for v in variables)),
               dict(name="Respuestas «No sabe o no responde»", value=missing)]
    return dict(checks=checks, reading=reading, duplicates=[] if duplicates_resolved else duplicated,
                blocking=sum(c["severity"] == "blocking" for c in checks), warnings=sum(c["severity"] == "warning" for c in checks),
                ok=sum(c["severity"] == "ok" for c in checks))
