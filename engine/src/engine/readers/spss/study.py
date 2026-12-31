"""Estudio real. Cada decisión de la persona crea una versión inmutable; su clave «r{estudio}.{huella}» depende del contenido."""

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import numpy as np
import polars as pl
from pydantic import BaseModel

from ...core.bases import effective_base
from ...core.states import NO_ANSWER, NOT_APPLICABLE, NOT_ASKED
from ...core.study import SCALE7, SCALE_NPS, Attribute, Cut, Dataset, Variable
from ...core.waves import compare_questionnaires
from ..dimensions import reader as dimensions
from ...exporters import spss
from . import reader, records, split
from .consent import Consent, cover
from .suggest import COLUMNS, CONCEPTS, MAX_ATTRIBUTES, SCALES, suggest

KEY = re.compile(r"r([0-9a-f]{16})\.([0-9a-f]{16})")
ID = re.compile(r"[0-9a-f]{16}")
WAVE = re.compile(r"20\d\d(0[1-9]|1[0-2])")
LABELS = {"sex": "Sexo", "age": "Edad", "zone": "Zona", "channel": "Canal", "reason": "Etapa o motivo"}
OUT_OF_RANGE_LIMIT = .01
READER = 4
"""Súbalo, junto con `WaveFile.CurrentReader` en la aplicación, cuando cambie lo que se entiende de un archivo ya cargado."""


class WaveFile(BaseModel):
    wave: str
    file: str
    keep_first: bool = False
    select: split.Selection | None = None
    """Solo si el archivo acumula varias olas: qué casos son de esta."""
    drop: list[int] = []
    """Posición, desde 0, de los registros del archivo que la persona eliminó del cálculo."""


class MappedVariable(BaseModel):
    name: str
    alias: str = ""
    concept: str | None = None
    """Sin concepto: variable propia, disponible en tablas si tiene categorías."""
    low: int | None = None
    high: int | None = None
    reverse: bool = False
    top: tuple[int, int] | None = None
    bottom: tuple[int, int] | None = None
    """Cortes en las notas originales, aunque la escala esté invertida."""
    missing: list[float] = []
    """Códigos que la persona declaró como «no sabe o no responde»."""


class AppliedChange(BaseModel):
    wave: str
    kind: str
    names: list[str]
    resolution: Literal["Equivalent", "Recode", "New", "Discontinued"]


class Definition(BaseModel):
    waves: list[WaveFile]
    variables: list[MappedVariable] = []
    changes: list[AppliedChange] = []
    consent: Consent | None = None


def root() -> Path:
    folder = os.environ.get("ENGINE_DATA")
    if not folder:
        raise ValueError("El motor no tiene una carpeta de datos configurada (ENGINE_DATA).")
    return Path(folder)


def study_folder(study: str) -> Path:
    if not ID.fullmatch(study):
        raise ValueError("Identificador de estudio no válido.")
    return root() / "studies" / study


def file_folder(study: str, file: str) -> Path:
    if not ID.fullmatch(file):
        raise ValueError("Identificador de archivo no válido.")
    return study_folder(study) / "files" / file


def import_file(study: str, file: str) -> dict[str, Any]:
    structure = _read(file_folder(study, file), file_folder(study, file))
    return dict(reader=READER, cases=structure["cases"], concepts=CONCEPTS, variables=suggest(structure["variables"]))


def _read(folder: Path, target: Path) -> dict[str, Any]:
    original = next((p for p in (folder / "original.sav", folder / "original.zsav") if p.exists()), None)
    if original is not None:
        return reader.read(original, target)
    if (folder / "original.mdd").exists() and (cases := next((p for p in (folder / "original.ddf", folder / "original.dzf") if p.exists()), None)):
        return dimensions.read(folder / "original.mdd", cases, target)
    raise ValueError("No se encontró el archivo original.")


def _labels(study: str, file: str) -> dict[str, dict[Any, str]]:
    """Todas las etiquetas del origen, también las de códigos sin respuesta y las de listas largas."""
    variables = _structure(study, file)["variables"]
    if any("labels" not in v for v in variables if not v["personal"]):  # archivo leído antes de que se guardaran
        with tempfile.TemporaryDirectory() as folder:
            variables = _read(file_folder(study, file), Path(folder))["variables"]
    return {v["name"]: {k: label for k, label in v.get("labels", [])} for v in variables}


def delete_file(study: str, file: str) -> None:
    folder = file_folder(study, file)
    if folder.exists():
        shutil.rmtree(folder)
    _structure.cache_clear()


@lru_cache(maxsize=64)
def _structure(study: str, file: str) -> dict[str, Any]:
    path = file_folder(study, file) / "meta.json"
    if not path.exists():
        raise ValueError("Los casos de una ola ya no están disponibles.")
    return json.loads(path.read_text("utf-8"))


def _cases(study: str, file: str) -> pl.DataFrame:
    return pl.read_parquet(file_folder(study, file) / "responses.parquet")


def split_preview(study: str, file: str, q: split.PreviewRequest) -> dict[str, Any]:
    return split.preview(_cases(study, file), _structure(study, file)["variables"], q)


def find_records(study: str, file: str, q: records.RecordsRequest) -> dict[str, Any]:
    return records.find(_cases(study, file), _meta(study, file), q)


def describe(study: str, file: str, q: records.Scope) -> dict[str, Any]:
    return records.describe(_cases(study, file), _meta(study, file), q)


def _meta(study: str, file: str) -> dict[str, dict[str, Any]]:
    return {v["name"]: v for v in _structure(study, file)["variables"]}


class Source:
    """Una ola del archivo, con los cambios entre olas ya aplicados."""

    def __init__(self, study: str, item: WaveFile, definition: Definition, loaded: dict[str, pl.DataFrame] | None = None):
        self.wave, self.item = item.wave, item
        self.meta = dict(_meta(study, item.file))
        loaded = {} if loaded is None else loaded
        if item.file not in loaded:
            loaded[item.file] = _cases(study, item.file)
        self.df = loaded[item.file]
        self.notes: list[list[str]] = _structure(study, item.file).get("notes", [])
        self.removed = 0
        if item.select is not None or item.drop:
            def mine(df: pl.DataFrame) -> pl.DataFrame:
                return df if item.select is None else split.select(df, item.select)

            everyone = mine(self.df).height
            self.df = mine(split.without(self.df, item.drop))
            self.removed = everyone - self.df.height
            if not self.df.height:
                raise ValueError(f"La ola {item.wave[:4]}-{item.wave[4:]} queda sin casos.")
            self.meta = {n: v if v["personal"] else {**v, "empty": self.df[n].null_count() == self.df.height} for n, v in self.meta.items()}
            self.notes = [[name, result if severity == "ok" else f"{result}. Cuenta el archivo completo, no solo esta ola", severity] for name, result, severity in self.notes]
        self.hidden: set[str] = set()
        self.recodes: dict[str, dict[str, str]] = {}
        self.consent = definition.consent
        for c in sorted(definition.changes, key=lambda c: c.wave):
            later = item.wave >= c.wave
            if c.kind == "renamed" and c.resolution == "Equivalent" and later:
                old, new = c.names
                if new in self.meta and old not in self.meta:
                    self.meta[old] = {**self.meta.pop(new), "name": old}
                    self.df = self.df.rename({new: old})
            elif c.resolution == "New" and not later or c.resolution == "Discontinued" and later:
                self.hidden.update(c.names[:1])
            elif c.resolution == "Recode" and later:
                previous = max((w for w in definition.waves if w.wave < c.wave), key=lambda w: w.wave, default=None)
                before = _meta(study, previous.file).get(c.names[0]) if previous else None
                if before and c.names[0] in self.meta:
                    old_codes = {label: value for value, label in before["options"]}
                    self.recodes[c.names[0]] = {value: old_codes[label] for value, label in self.meta[c.names[0]]["options"] if label in old_codes}

    def has(self, name: str) -> bool:
        return name in self.meta and not self.meta[name]["personal"] and name not in self.hidden

    def denied(self) -> pl.Series:
        """Registros que no autorizan compartir sus datos."""
        return self.consent.denied(self.df, self.meta) if self.consent else pl.Series([False] * self.df.height, dtype=pl.Boolean)

    def id_values(self, name: str | None) -> list[str | None]:
        if name is None or not self.has(name):
            return [None] * self.df.height
        return [None if v is None or reader.code(v) == "" else reader.code(v) for v in self.df[name].to_list()]

    def numbers(self, v: MappedVariable) -> tuple[np.ndarray, int]:
        """Enteros válidos o un estado negativo, y cuántos casos quedaron fuera de la escala."""
        if not self.has(v.name) or self.meta[v.name]["kind"] != "num":
            return np.full(self.df.height, NOT_ASKED), 0
        info = self.meta[v.name]
        x = self.df[v.name].to_numpy().astype(float)
        empty = np.isnan(x)
        out = np.full(len(x), NOT_APPLICABLE)
        state = np.zeros(len(x), dtype=int)
        for lo, hi in info["ranges"]:
            state[(x >= lo) & (x <= hi)] = NO_ANSWER
        for value, kind in info["missing"]:
            state[x == float(value)] = NO_ANSWER if kind == "no_answer" else NOT_APPLICABLE
        for value in v.missing:
            state[x == value] = NO_ANSWER
        for value, old in self.recodes.get(v.name, {}).items():
            x = np.where(self.df[v.name].to_numpy() == float(value), float(old), x)
        inside = ~empty & (state == 0) & (x >= v.low) & (x <= v.high) & (np.floor(np.where(empty, 0, x)) == np.where(empty, 0, x))
        outside = int((~empty & (state == 0) & ~inside).sum())
        out[inside] = (v.low + v.high - x[inside] if v.reverse else x[inside]).astype(int)
        out[state != 0] = state[state != 0]
        out[~empty & (state == 0) & ~inside] = NO_ANSWER
        return out, outside

    def categories(self, name: str) -> pl.Series:
        if not self.has(name) or not self.meta[name]["options"]:
            return pl.Series(name, [None] * self.df.height, dtype=pl.String)
        column = self.df[name]
        convert = float if column.dtype.is_numeric() else str
        return column.replace_strict({convert(value): label for value, label in self.meta[name]["options"]}, default=None, return_dtype=pl.String)


def _cut(v: MappedVariable) -> Cut:
    concept = v.concept or ""
    if v.low is None or v.high is None or not 0 <= v.low < v.high <= 100:
        raise ValueError(f"{v.name}: escriba la escala, por ejemplo «1 a 7».")
    standard = SCALE_NPS if concept == "cex.nps" else SCALE7
    if (v.low, v.high) == (standard.low, standard.high) and v.top is None and v.bottom is None:
        return standard
    if v.top is None or v.bottom is None:
        raise ValueError(f"{v.name}: la escala {v.low} a {v.high} no tiene cortes definidos. Escriba qué notas son favorables y cuáles desfavorables.")
    top, bottom = v.top, v.bottom
    if v.reverse:
        top, bottom = ((v.low + v.high - hi, v.low + v.high - lo) for lo, hi in (top, bottom))
    for lo, hi in (top, bottom):
        if not v.low <= lo <= hi <= v.high:
            raise ValueError(f"{v.name}: los cortes deben estar dentro de la escala {v.low} a {v.high}.")
    if bottom[1] >= top[0]:
        raise ValueError(f"{v.name}: las notas favorables y desfavorables se cruzan, o la dirección de la escala está al revés.")
    return Cut(v.low, v.high, tuple(top), tuple(bottom))



def _label(v: MappedVariable) -> str:
    return (v.alias or v.name) + (" (escala invertida)" if v.reverse else "")


def _merge_options(sources: list[Source], name: str) -> list[str]:
    out: dict[str, None] = {}
    for s in sources:
        if s.has(name):
            out.update({label: None for _, label in s.meta[name]["options"]})
    return list(out)


def _unique(ids: list[str | None], keep_first: bool) -> tuple[np.ndarray, list[str]]:
    """Qué filas entran al cálculo y qué ID se repiten."""
    seen: set[str] = set()
    repeated: list[str] = []
    keep = np.ones(len(ids), dtype=bool)
    for i, value in enumerate(ids):
        if value is not None and value in seen:
            repeated.append(value)
            keep[i] = not keep_first
        seen.add(value or "")
    return keep, repeated


def processed(key: str, wave: str) -> list[spss.Column]:
    """Las variables de la ola como quedaron tras el mapeo y los cambios entre olas, con los códigos del origen."""
    _, _, definition = _dataset(key)
    study = KEY.fullmatch(key)[1]  # type: ignore[index]
    item = next((w for w in definition.waves if w.wave == wave), None)
    if item is None:
        raise LookupError("La ola pedida no existe.")
    s = Source(study, item, definition)
    ident = next((v.name for v in definition.variables if v.concept == "core.id"), None)
    keep = pl.Series(_unique(s.id_values(ident), item.keep_first)[0])
    labels, before = _labels(study, item.file), {c.names[0]: c.names[1] for c in definition.changes if c.kind == "renamed" and c.resolution == "Equivalent"}
    mapped = {v.name: v for v in definition.variables}
    if s.consent:
        s.df = cover(s.df, s.consent.columns(s.df), s.denied())
    out = []
    for name, info in s.meta.items():
        if name not in mapped or not s.has(name):  # excluida o discontinuada
            continue
        source = name if name in labels else before.get(name, name)
        found, values = labels.get(source, {}), s.df[name].filter(keep)
        c = spss.Column(name, info["label"], values, found)
        if info["kind"] == "date":
            c.values, c.labels = values.str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False), {}
        elif info["kind"] == "num":
            c.missing = [float(value) for value, _ in info["missing"]] + mapped[name].missing
            c.ranges = [r for r in info["ranges"] if all(np.isfinite(r))]
            codes = {float(new): float(old) for new, old in s.recodes.get(name, {}).items()}
            after = {codes.get(k, k) for k in found}
            if codes and len(after) == len(found):  # si dos categorías quedaran con el mismo código, se conserva el original
                c.values, c.labels = values.replace(codes), {codes.get(k, k): v for k, v in found.items()}
        out.append(c)
    return out


def build(study: str, version: str, definition: Definition) -> tuple[Dataset, dict[str, dict[str, Any]]]:
    """Dataset y, por ola, lo que encontró la validación."""
    if not definition.waves:
        raise ValueError("El estudio no tiene olas.")
    items = sorted(definition.waves, key=lambda w: w.wave)
    if len({w.wave for w in items}) != len(items) or not all(WAVE.fullmatch(w.wave) for w in items):
        raise ValueError("Las olas deben ser meses distintos.")
    for c in definition.changes:
        if c.kind == "scale_changed" and c.resolution in ("Equivalent", "Recode"):
            raise ValueError(f"{c.names[0]}: no se pueden unir dos escalas distintas sin una fórmula de conversión. Elija «Nueva» o «Discontinuada».")
    loaded: dict[str, pl.DataFrame] = {}
    sources = [Source(study, w, definition, loaded) for w in items]
    single: dict[str, MappedVariable] = {}
    attributes: list[MappedVariable] = []
    own: list[MappedVariable] = []
    for v in definition.variables:
        if v.concept is None:
            own.append(v)
        elif v.concept not in CONCEPTS:
            raise ValueError(f"{v.name}: el concepto «{v.concept}» no existe.")
        elif v.concept == "cex.attribute":
            attributes.append(v)
        elif v.concept in single:
            raise ValueError(f"«{CONCEPTS[v.concept]}» ya está asociado a {single[v.concept].name}. Rechace esa asociación antes de usar {v.name}.")
        else:
            single[v.concept] = v
    if len(attributes) > MAX_ATTRIBUTES:
        raise ValueError(f"Se admiten hasta {MAX_ATTRIBUTES} atributos. Rechace los que no necesite.")
    for v in definition.variables:
        kinds = {s.meta[v.name]["kind"] for s in sources if s.has(v.name)}
        if v.concept in SCALES | {"core.weight"} and kinds - {"num"}:
            options = next((s.meta[v.name]["options"] for s in sources if s.has(v.name) and s.meta[v.name]["options"]), [])
            if not options:
                raise ValueError(f"{v.name}: es una variable de texto y ese concepto necesita números.")
            examples = "; ".join(f"{name} = «{label[:40]}»" for name, label in options[:3])
            raise ValueError(f"{v.name}: tiene categorías, pero no se reconoce qué nota es cada una. Así están escritas: {examples}.")
        if v.concept in COLUMNS and v.concept not in SCALES and kinds and not _merge_options(sources, v.name):
            raise ValueError(f"{v.name}: tiene más de {reader.MAX_OPTIONS} valores distintos. Use una variable con categorías o tramos.")

    cuts = {COLUMNS[c]: _cut(single[c]) for c in ("cex.satisfaction_overall", "cex.nps", "cex.ces") if c in single}
    shown = [Attribute(f"attr{i + 1}", v.alias or v.name, v.name, _cut(v)) for i, v in enumerate(attributes)]
    if len({a.name for a in shown}) != len(shown):
        raise ValueError("Dos atributos tienen el mismo nombre corto. Cambie uno en Mapeo.")
    options = {COLUMNS[c]: _merge_options(sources, v.name) for c, v in single.items() if c in COLUMNS and c not in SCALES}
    own = [v for v in own if 2 <= len(_merge_options(sources, v.name)) <= reader.MAX_OPTIONS]
    variables = [Variable(v.name, _label(v), COLUMNS[c], "num" if c in SCALES else "cat") for c, v in single.items() if c in COLUMNS]
    variables += [Variable(a.source, a.name, a.column) for a in shown]
    variables += [Variable(v.name, v.alias or v.name, f"own_{i}", "cat") for i, v in enumerate(own)]
    options |= {f"own_{i}": _merge_options(sources, v.name) for i, v in enumerate(own)}
    if "cex.verbatim" in single:
        variables.append(Variable(single["cex.verbatim"].name, _label(single["cex.verbatim"]), "verbatim", "text"))
    ident, date, weight, text = (single[c].name if c in single else None for c in ("core.id", "core.date", "core.weight", "cex.verbatim"))

    frames, reports = [], {}
    for s in sources:
        n = s.df.height
        ids = s.id_values(ident)
        keep, repeated = _unique(ids, s.item.keep_first)
        outside: dict[str, int] = {}
        states = {NO_ANSWER: 0}
        columns: dict[str, Any] = {"id": [v or f"fila {i + 1}" for i, v in enumerate(ids)], "wave": [s.wave] * n}
        for concept, column in COLUMNS.items():
            if concept in SCALES:
                if concept in single:
                    columns[column], count = s.numbers(single[concept])
                    outside |= {single[concept].name: count} if count else {}
                    states[NO_ANSWER] += int((columns[column] == NO_ANSWER).sum())
                else:
                    columns[column] = np.full(n, NOT_ASKED)
            else:
                columns[column] = s.categories(single[concept].name if concept in single else "")
        for a, v in zip(shown, attributes):
            columns[a.column], count = s.numbers(v)
            outside |= {v.name: count} if count else {}
            states[NO_ANSWER] += int((columns[a.column] == NO_ANSWER).sum())
        for i, v in enumerate(own):
            columns[f"own_{i}"] = s.categories(v.name)
        columns["verbatim"] = ["" if v is None else reader.hide_contacts(str(v)) for v in s.df[text].to_list()] if text and s.has(text) else [""] * n
        w = s.df[weight].to_numpy().astype(float) if weight and s.has(weight) else np.ones(n)
        bad_weight = int((~np.isfinite(w) | (w <= 0)).sum())
        columns["denied"] = s.denied()
        if text and s.consent and text in s.consent.hide:
            columns["verbatim"] = ["" if no else v for v, no in zip(columns["verbatim"], columns["denied"].to_list())]
        columns["weight"] = np.where(np.isfinite(w) & (w > 0), w, 0.0)
        dates = _iso_dates(s, date)
        frame = pl.DataFrame(columns).filter(pl.Series(keep))
        frames.append(frame)
        month = f"{s.wave[:4]}-{s.wave[4:]}"
        total = max(1, n)
        reports[s.wave] = dict(
            read=n, cases=frame.height, unique=len({v for v in ids if v is not None}), id=ident, empty_ids=sum(v is None for v in ids) if ident and s.has(ident) else 0,
            id_found=bool(ident and s.has(ident)), repeated=sorted(set(repeated)), resolved=s.item.keep_first, outside=outside,
            outside_blocking=[k for k, c in outside.items() if c / total > OUT_OF_RANGE_LIMIT],
            bad_weight=bad_weight, weight=weight, empty=[m["name"] for m in s.meta.values() if m["empty"]],
            contact=[m["name"] for m in s.meta.values() if m.get("contact") and s.has(m["name"]) and m["name"] in {v.name for v in definition.variables}],
            consent=definition.consent, denied=int(frame["denied"].sum()),
            dates_outside=0 if s.item.select and s.item.select.first and s.item.select.variable == date else sum(not d.startswith(month) for d in dates), removed=s.removed, has_date=bool(dates), variables=len(s.meta), no_answer=states[NO_ANSWER],
            missing=[v.name for v in [*single.values(), *attributes] if v.name not in s.meta],
            texts=int(bool(text and s.has(text))), notes=s.notes, effective=effective_base(frame["weight"].to_numpy()))
    ds = Dataset(key=f"r{study}.{version}", module="CEX", waves=[s.wave for s in sources], responses=pl.concat(frames), synthetic=False, cuts=cuts,
                 attributes=shown, options=options, variables=variables, has_text=text is not None, has_weight=weight is not None)
    if definition.consent:
        _check_consent(definition.consent, sources, ident)
    for name in ("cex.satisfaction_overall", "cex.nps", "cex.ces"):
        _check_new_scale(definition, single.get(name), sources)
    for v in attributes:
        _check_new_scale(definition, v, sources)
    return ds, reports


def _check_consent(consent: Consent, sources: list[Source], ident: str | None) -> None:
    if not any(consent.variable in s.meta for s in sources):
        raise ValueError(f"El estudio no tiene la variable de autorización {consent.variable}.")
    if ident in consent.hide or consent.variable in consent.hide:
        raise ValueError("No se puede ocultar la variable que identifica cada encuesta ni la propia pregunta de autorización.")


def _check_new_scale(definition: Definition, v: MappedVariable | None, sources: list[Source]) -> None:
    """Al iniciar una serie con otra escala, el mapeo debe usar la escala nueva."""
    if v is None:
        return
    for c in definition.changes:
        if c.kind == "scale_changed" and c.resolution == "New" and c.names[0] == v.name:
            s = next((s for s in sources if s.wave == c.wave), None)
            if s and s.has(v.name) and (s.meta[v.name]["low"], s.meta[v.name]["high"]) != (v.low, v.high):
                info = s.meta[v.name]
                raise ValueError(f"{v.name} cambió a la escala {info['low']} a {info['high']}. Actualice primero su escala y sus cortes en Mapeo.")


def _iso_dates(s: Source, name: str | None) -> list[str]:
    if not name or not s.has(name) or s.meta[name]["kind"] != "date":
        return []
    return [d for d in s.df[name].to_list() if d]


def blocking(report: dict[str, Any]) -> int:
    return sum([not report["id_found"], report["empty_ids"] > 0, bool(report["repeated"]) and not report["resolved"], report["bad_weight"] > 0, bool(report["outside_blocking"])])


def validation(report: dict[str, Any], wave: str, previous: int | None, miles: Callable[[int], str]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, result: str, severity: str = "ok", items: list[str] | None = None) -> None:
        """`items`: la lista completa cuando el resultado solo nombra las primeras."""
        checks.append(dict(name=name, result=result, severity=severity, items=items if items and len(items) > 6 else []))

    def listing(items: list[str]) -> str:
        return ", ".join(items[:6]) + (f" y {len(items) - 6} más" if len(items) > 6 else "")

    r = report
    add("Casos", f"{miles(r['read'])} leídos" + (f", {miles(r['unique'])} con ID único" if r["id_found"] else ""))
    if r["removed"]:
        add("Registros eliminados", f"{miles(r['removed'])} no entran al cálculo ni a las salidas. La justificación está en «Eliminar registros»")
    if not r["id_found"]:
        add("Identificador", "Indique en Mapeo qué variable identifica cada encuesta" if not r["id"] else f"Esta ola no tiene la variable {r['id']}", "blocking")
    else:
        add("ID vacío", f"{miles(r['empty_ids'])} casos. Corrija el archivo y reemplace la ola" if r["empty_ids"] else "0 casos", "blocking" if r["empty_ids"] else "ok")
        if not r["repeated"]:
            add("ID duplicados", "0 registros")
        elif r["resolved"]:
            add("ID duplicados", f"{len(r['repeated'])} {'resuelto' if len(r['repeated']) == 1 else 'resueltos'}: se conserva el primer registro")
        else:
            add("ID duplicados", f"{len(r['repeated'])} ID {'repetido' if len(r['repeated']) == 1 else 'repetidos'}: {listing(r['repeated'])}", "blocking")
    if r["weight"]:
        add("Peso del archivo", f"{r['weight']}: {miles(r['bad_weight'])} casos sin peso, en cero o negativo. Corrija el archivo o rechace esa asociación" if r["bad_weight"] else f"{r['weight']}: todos los pesos son positivos",
            "blocking" if r["bad_weight"] else "ok")
    out = [f"{k}: {miles(c)} casos" for k, c in r["outside"].items()]
    add("Notas fuera de la escala", f"{listing(out)}. Revise la escala en Mapeo; esos casos no entran al cálculo" if out else "0 casos",
        "blocking" if r["outside_blocking"] else "warning" if out else "ok", out)
    if r["missing"]:
        add("Variables que faltan en esta ola", f"{listing(r['missing'])}: se tratan como «No se preguntó»", "warning", r["missing"])
    add("Variables vacías", f"{listing(r['empty'])} sin respuestas" if r["empty"] else "Ninguna", "warning" if r["empty"] else "ok", r["empty"])
    if r["has_date"]:
        add("Fechas fuera de la ola", f"{miles(r['dates_outside'])} encuestas fuera de {wave[:4]}-{wave[4:]}" if r["dates_outside"] else "0 casos", "warning" if r["dates_outside"] else "ok")
    if c := r["consent"]:
        add("Autorización de datos", f"{miles(r['denied'])} registros no autorizan según {c.variable}: en ellos se ocultan {listing(c.hide)}", "ok", c.hide)
    elif r["contact"]:
        add("Autorización de datos", f"Sin regla: {listing(r['contact'])} {'sale' if len(r['contact']) == 1 else 'salen'} de todos los registros. Defínala en «Autorización de datos»", "warning", r["contact"])
    for note in r["notes"]:
        add(*note)
    if previous:
        change = 100 * (r["cases"] - previous) / previous
        add("Diferencias con la ola anterior", f"Casos: {miles(r['cases'])} frente a {miles(previous)}", "warning" if abs(change) > 10 else "ok")
    reading = [dict(name="Variables", value=r["variables"]), dict(name="Registros que no autorizan", value=r["denied"]), dict(name="Textos abiertos asociados", value=r["texts"]),
               dict(name="Respuestas «No sabe o no responde»", value=r["no_answer"])]
    return dict(checks=checks, reading=reading, duplicates=[] if r["resolved"] else r["repeated"], blocking=sum(c["severity"] == "blocking" for c in checks),
                warnings=sum(c["severity"] == "warning" for c in checks), ok=sum(c["severity"] == "ok" for c in checks))


def save(study: str, definition: Definition) -> dict[str, Any]:
    """Comprueba la definición completa antes de escribirla. Una versión guardada no se modifica."""
    text = definition.model_dump_json(exclude=None if definition.consent else {"consent"})
    version = hashlib.sha256(text.encode()).hexdigest()[:16]
    ds, reports = build(study, version, definition)
    folder = study_folder(study) / "snapshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{version}.json"
    if not path.exists():
        temporary = path.with_suffix(".tmp")
        temporary.write_text(text, "utf-8")
        temporary.replace(path)
    _remember(ds.key, (ds, reports, definition))
    problems = [] if {"sat", "nps"} & set(ds.cuts) else ["asociar satisfacción general o recomendación en Mapeo"]
    return dict(key=ds.key, problems=problems, has_weight=ds.has_weight, has_text=ds.has_text,
                waves=[dict(wave=w, cases=r["cases"], effective=r["effective"], duplicates=r["repeated"], blocking=blocking(r)) for w, r in reports.items()])


Built = tuple[Dataset, dict[str, dict[str, Any]], Definition]
_built: OrderedDict[str, Built] = OrderedDict()
_lock = threading.Lock()


def _remember(key: str, value: Built) -> Built:
    with _lock:
        _built[key] = value
        _built.move_to_end(key)
        while len(_built) > 6:
            _built.popitem(last=False)
    return value


def _dataset(key: str) -> Built:
    if (value := _built.get(key)) is not None:
        return value
    m = KEY.fullmatch(key)
    path = study_folder(m[1]) / "snapshots" / f"{m[2]}.json"
    if not path.exists():
        raise LookupError("La versión del estudio no existe.")
    definition = Definition.model_validate_json(path.read_text("utf-8"))
    return _remember(key, (*build(m[1], m[2], definition), definition))


def is_real(key: str) -> bool:
    return KEY.fullmatch(key) is not None


def load(key: str) -> Dataset:
    return _dataset(key)[0]


def reports(key: str) -> dict[str, dict[str, Any]]:
    return _dataset(key)[1]


def consent(key: str) -> Consent | None:
    return _dataset(key)[2].consent


def changes(key: str) -> list[dict[str, Any]]:
    """Compara las dos últimas olas, solo en las variables que usa el cálculo."""
    study = KEY.fullmatch(key)[1]
    definition = _dataset(key)[2]
    items = sorted(definition.waves, key=lambda w: w.wave)
    if len(items) < 2:
        return []
    mapped = {v.name for v in definition.variables if v.concept and not v.concept.startswith("core.")}
    scored = {v.name for v in definition.variables if v.concept in ("cex.satisfaction_overall", "cex.nps", "cex.ces", "cex.attribute")}
    applied = {(c.wave, c.kind, tuple(c.names)) for c in definition.changes}

    def questions(item: WaveFile) -> dict[str, Any]:
        earlier = WaveFile(wave=item.wave, file=item.file, select=item.select, drop=item.drop)
        s = Source(study, earlier, definition.model_copy(update={"changes": [c for c in definition.changes if c.kind == "renamed" and c.wave < items[-1].wave]}))
        return {n: {"text": v["label"], "options": dict(v["options"]) if v.get("labeled") else {}, **({"scale": f"{v['low']} a {v['high']}"} if v["low"] is not None else {})}
                for n, v in s.meta.items() if not v["personal"]}

    found = compare_questionnaires({"questions": questions(items[-2]), "brands": {}}, {"questions": questions(items[-1]), "brands": {}}, scored)
    return [c for c in found if mapped & set(c["names"]) and c["kind"] != "question_added" and (items[-1].wave, c["kind"], tuple(c["names"])) not in applied]
