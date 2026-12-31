"""Lee .sav y .zsav. Guarda los casos en Parquet y la estructura en JSON. Los datos personales no se copian."""

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import polars as pl
import pyreadstat

from ...core.mapping import normalize

NO_ANSWER_TEXT = re.compile(r"^(ns|nr|ns ?nr|nsnr|n s n r|ns nc|nc|no sabe.*|no responde.*|no contesta.*|sin respuesta|no respuesta|prefiere no.*|prefiero no.*|no recuerda.*)$")
NOT_APPLICABLE_TEXT = re.compile(r"^(na|n a|no aplica.*|no corresponde.*|no procede.*|no evalua.*|no utilizo.*|no uso.*)$")
PERSONAL = re.compile(r"\b((nombres?|apellidos?|rut|dni|cedula|pasaporte|telefonos?|celular|movil|fonos?|e ?mails?|correos?|direccion|domicilio|patente) ?\d*|\w*phone ?numbers?\d*)\b")
PHONE = re.compile(r"(56)?9\d{8}")
CONTACT = re.compile(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}|\+?\d[\d\s.-]{7,}\d|\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
ONLY_CONTACT = re.compile(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}|\+\d[\d\s().-]{7,}\d|\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]")
MAX_OPTIONS = 30
MAX_LABELED = 200
"""Con etiquetas en el origen, una lista larga (ejecutivos, oficinas) sigue siendo una lista de categorías."""
SPECIAL_CODES = {77, 88, 89, 90, 96, 97, 98, 99, 888, 889, 996, 997, 998, 999, 9998, 9999}


def hide_contacts(text: str) -> str:
    """Un correo, teléfono o RUT escrito dentro de un comentario no llega a las pantallas."""
    return CONTACT.sub("[dato personal]", text)


def special(label: str) -> str | None:
    """«no_answer», «not_applicable» o nada, según el texto de la opción."""
    text = normalize(label)
    return "no_answer" if NO_ANSWER_TEXT.match(text) else "not_applicable" if NOT_APPLICABLE_TEXT.match(text) else None


def whole(x: Any) -> bool:
    return isinstance(x, int | float) and float(x).is_integer()


def code(x: Any) -> str:
    """1.0 → «1». Un código decimal conserva sus decimales."""
    return str(int(x)) if whole(x) else str(x).strip()


def detect_scale(codes: list[float]) -> tuple[int, int] | None:
    """Escala entera de hasta 11 puntos. Que nadie elija la nota 1 no cambia la escala."""
    if not codes or not all(whole(c) for c in codes):
        return None
    low, high = int(min(codes)), int(max(codes))
    if low < 0 or high > 10 or high == low and high not in (5, 7, 10):
        return None
    return (1 if low > 1 and high >= 5 else low), high


def _iso(column: pl.Series) -> pl.Series:
    return column.dt.strftime("%Y-%m-%d") if column.dtype.is_temporal() and column.dtype != pl.Time else column.cast(pl.String)


def is_personal(name: str, label: str, column: pl.Series, labeled: bool) -> bool:
    named = bool(PERSONAL.search(normalize(name)) or (PERSONAL.search(normalize(label)) and len(label) < 60))
    if column.dtype.is_numeric():  # un teléfono o un RUT guardado como número
        return named and not labeled and (column.max() or 0) >= 1_000_000
    if column.dtype != pl.String:
        return False
    if named:
        return True
    sample = [v for v in column.drop_nulls().head(500).to_list() if v.strip()]
    return len(sample) >= 5 and (sum(bool(ONLY_CONTACT.fullmatch(v.strip())) for v in sample) > .2 * len(sample)
                                 or sum(bool(PHONE.fullmatch(v.strip())) for v in sample) > .8 * len(sample))


def describe(name: str, label: str, column: pl.Series, labels: dict[Any, str], ranges: Sequence[tuple] = (), states: dict[Any, str] | None = None,
             battery: str | None = None) -> tuple[dict[str, Any], pl.Series | None]:
    """Estructura de una variable y su columna limpia. `states`: valores que el origen ya declara como «no responde» o «no aplica». Sin columna si es un dato personal."""
    temporal = column.dtype.is_temporal()
    info: dict[str, Any] = dict(name=name, label=label, personal=False, kind="text", low=None, high=None, options=[], missing=[], empty=False)
    if battery:
        info["battery"] = battery
    if temporal:
        info["kind"], column = "date", _iso(column)
    elif column.dtype == pl.String:
        column = column.str.strip_chars()
        column = pl.select(pl.when(column == "").then(None).otherwise(column)).to_series().alias(name)
    else:
        column = column.cast(pl.Float64).fill_nan(None)
        info["kind"] = "num"
    info["empty"] = column.null_count() == len(column)
    if not temporal and is_personal(name, label, column, bool(labels)):
        info["personal"] = True
        return info, None
    values = [v for v in column.unique().drop_nulls().to_list()] if not temporal else []

    def missing_state(v: Any) -> str | None:
        text = (states or {}).get(v) or (special(labels[v]) if v in labels else None)
        if text:
            return text
        try:
            return "no_answer" if any(lo <= v <= hi for lo, hi in ranges) else None
        except TypeError:
            return None

    everything = sorted({*values, *labels}, key=lambda v: (isinstance(v, str), v)) if len(values) <= 2000 else []
    found = {v: s for v in everything if (s := missing_state(v))}
    info["missing"] = [[code(v), s] for v, s in found.items()]
    info["ranges"] = [r for r in ranges if all(isinstance(x, int | float) for x in r)]
    valid = [v for v in everything if v not in found]
    if valid and len(valid) <= (MAX_LABELED if labels else MAX_OPTIONS):
        info["options"] = [[code(v), labels.get(v, code(v))] for v in valid]
    if info["kind"] == "num" and valid:
        scale = detect_scale(valid)
        suspects = [v for v in valid if v < 0 or v in SPECIAL_CODES]
        if not scale and suspects:  # «99» sin etiqueta especial: se propone como «no responde», no se aplica solo
            scale = detect_scale([v for v in valid if v not in suspects])
            info["suspects"] = [code(v) for v in suspects] if scale else []
        if scale:
            info["low"], info["high"] = scale
    info["labeled"] = bool(labels)
    info["labels"] = [[k.strip() if isinstance(k, str) else float(k), v] for k, v in labels.items() if isinstance(k, str | int | float)]
    info["distinct"] = len(values)
    return info, column.alias(name)


def save(folder: Path, cases: int, variables: list[dict[str, Any]], columns: list[pl.Series], **more: Any) -> dict[str, Any]:
    """Escribe los casos y la estructura; cada archivo aparece completo o no aparece."""
    if not columns:
        raise ValueError("El archivo no tiene variables utilizables.")
    folder.mkdir(parents=True, exist_ok=True)
    structure = dict(cases=cases, variables=variables, **more)
    for path, write in ((folder / "responses.parquet", lambda p: pl.DataFrame(columns).write_parquet(p)),
                        (folder / "meta.json", lambda p: p.write_text(json.dumps(structure, ensure_ascii=False, default=str), "utf-8"))):
        temporary = path.with_suffix(path.suffix + ".tmp")
        write(temporary)
        temporary.replace(path)
    return structure


def read(original: Path, folder: Path) -> dict[str, Any]:
    """Convierte el archivo original, que no se modifica. Devuelve la estructura."""
    try:
        df, meta = pyreadstat.read_sav(str(original), user_missing=True, output_format="polars")
    except Exception as e:
        raise ValueError("El archivo no se puede leer como SPSS. Ábralo en SPSS y guárdelo otra vez como .sav.") from e
    if not df.height:
        raise ValueError("El archivo no tiene casos.")
    variables: list[dict[str, Any]] = []
    columns: list[pl.Series] = []
    for name in df.columns:
        labels = {k: str(v).strip() for k, v in (meta.variable_value_labels.get(name) or {}).items()}
        ranges = [(r["lo"], r["hi"]) for r in (meta.missing_ranges or {}).get(name, [])]
        info, column = describe(name, (meta.column_names_to_labels.get(name) or name).strip(), df[name], labels, ranges)
        variables.append(info)
        if column is not None:
            columns.append(column)
    known = {v["name"]: v for v in variables}
    sets = []
    for name, s in (meta.mr_sets or {}).items():
        members = [m for m in s["variable_list"] if m in known]
        if members:
            for m in members:
                known[m]["part"] = True
            sets.append(dict(name=name.lstrip("$"), label=(s["label"] or name).strip(), counted=code(_counted(s["counted_value"])) if s["is_dichotomy"] else None,
                             members=[[m, known[m]["label"]] for m in members]))
    return save(folder, df.height, variables, columns, multiple_sets=len(meta.mr_sets or {}), sets=sets)


def _counted(value: Any) -> Any:
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


__all__ = ["MAX_OPTIONS", "code", "describe", "detect_scale", "read", "save", "special", "whole"]
