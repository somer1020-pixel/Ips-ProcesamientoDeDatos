"""Preguntas de un estudio real como se tabulan en un proceso: notas, categorías y múltiples, con todas sus respuestas."""

import re
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from ..core.study import SCALE7, Cut
from ..readers.spss import reader
from ..readers.spss import study as real
from ..readers.spss.suggest import SCALES

TAG = re.compile(r"</?[a-zA-Z][^<>]*>")
PLACE = re.compile(r"\{#[^}]*\}")


@dataclass
class Question:
    id: str
    label: str
    kind: str
    """scale, single o multi."""
    options: list[str] = field(default_factory=list)
    cut: Cut | None = None
    """Solo si hay cortes: 1 a 7, o los escritos en Mapeo."""
    mapped: real.MappedVariable | None = None
    overall: bool = False
    coded: bool = False
    """Tiene etiquetas en el origen, a diferencia de un texto con pocos valores distintos."""

    @property
    def title(self) -> str:
        return self.label if self.kind == "multi" else f"{self.id} | {self.label}"


def clean(text: str) -> str:
    """«¿Compra en {#TIENDA} ?» → «¿Compra en ...?»"""
    return re.sub(r"\s+([?.,;:!])", r"\1", " ".join(PLACE.sub("...", TAG.sub("", text)).split())).strip(" :") or text


def _numbered(options: list[list[str]]) -> bool:
    """Las etiquetas son notas: «1», «7 Muy satisfecho», con extremos que pueden ser solo texto."""
    return sum(bool(re.match(rf"\W*{re.escape(code)}\b", label)) for code, label in options) * 2 >= len(options)


def _labels(info: dict[str, Any]) -> dict[str, str]:
    """Código → etiqueta, también las de «no sabe»: en un proceso son una respuesta más. En el orden del cuestionario."""
    out = {reader.code(k): v for k, v in info.get("labels", [])}
    return out | {code: label for code, label in info["options"] if code not in out}


def _parts(key: str) -> tuple[str, real.Definition, list[dict[str, Any]], dict[str, str]]:
    """El estudio, su definición, la estructura de cada ola desde la más reciente y los nombres nuevos de las variables renombradas."""
    _, _, definition = real._dataset(key)
    study = real.KEY.fullmatch(key)[1]  # type: ignore[index]
    files = [real._structure(study, w.file) for w in sorted(definition.waves, key=lambda w: w.wave, reverse=True)]
    renamed = {c.names[0]: c.names[1] for c in definition.changes if c.kind == "renamed" and c.resolution == "Equivalent"}
    return study, definition, files, renamed


def catalog(key: str) -> list[Question]:
    _, definition, files, renamed = _parts(key)
    mapped = {v.name: v for v in definition.variables}
    metas = [{v["name"]: v for v in f["variables"]} for f in files]
    out: dict[str, Question] = {}
    owner: dict[str, str] = {}
    for f in files:
        for s in f.get("sets", []):
            names = [m for m, _ in s["members"] if m in mapped]
            if not names:
                continue
            owner.update((m, s["name"]) for m in names)
            q = out.setdefault(s["name"], Question(s["name"], clean(s["label"]), "multi", coded=True))
            members = {m: label for m, label in s["members"]}
            info = {v["name"]: v for v in f["variables"]}
            found = [members[m] for m in names] if s["counted"] is not None else [x for m in names for x in _labels(info[m]).values()]
            q.options.extend(x for x in dict.fromkeys(found) if x not in q.options)
    first: dict[str, Question] = {}
    for v in definition.variables:
        if v.name in owner:  # la múltiple ocupa el lugar de su primera variable
            first.setdefault(owner[v.name], out[owner[v.name]])
            continue
        infos = [i for m in metas if (i := m.get(v.name) or m.get(renamed.get(v.name, ""))) and not i["personal"]]
        if not infos or all(i["empty"] for i in infos):
            continue
        info = infos[0]
        label = clean(info.get("item") or info["label"])
        overall = v.concept == "cex.satisfaction_overall"
        if v.concept in SCALES:
            first[v.name] = Question(v.name, label, "scale", [], real._cut(v), v, overall, True)
            continue
        if info["kind"] == "date" or v.concept == "core.weight":
            continue
        if info["kind"] == "num" and info["low"] is not None and info["high"] - info["low"] >= 3 and _numbered(info["options"]):
            scale = v.model_copy(update=dict(low=info["low"], high=info["high"], reverse=False))
            first[v.name] = Question(v.name, label, "scale", [], SCALE7 if (info["low"], info["high"]) == (1, 7) else None, scale, False, info["labeled"])
            continue
        options = list(dict.fromkeys(x for i in infos if i["options"] for x in _labels(i).values()))
        if options:
            first[v.name] = Question(v.name, label, "single", options, coded=bool(info.get("labeled")))
    return list(first.values())


def answers(key: str, wave: str, wanted: list[Question], texts: list[str] = ()) -> pl.DataFrame:  # type: ignore[assignment]
    """Una columna por pregunta y una fila por encuesta, en el mismo orden que las respuestas de esa ola. Nulo: no respondió."""
    study, definition, _, _ = _parts(key)
    item = next(w for w in definition.waves if w.wave == wave)
    s = real.Source(study, item, definition)
    ident = next((v.name for v in definition.variables if v.concept == "core.id"), None)
    keep = pl.Series(real._unique(s.id_values(ident), item.keep_first)[0])
    sets = {x["name"]: x for x in real._structure(study, item.file).get("sets", [])}
    n = s.df.height
    out: dict[str, pl.Series] = {}
    for q in wanted:
        if q.kind == "scale":
            x = pl.Series(s.numbers(q.mapped)[0], dtype=pl.Int64)  # type: ignore[arg-type]
            out[q.id] = pl.select(pl.when(x >= 0).then(x)).to_series()
        elif q.kind == "single":
            out[q.id] = _text(s, q.id) if s.has(q.id) else pl.Series([None] * n, dtype=pl.String)
        else:
            chosen, answered = [], []
            group = sets.get(q.id, dict(members=[], counted=None))
            for name, label in group["members"]:
                if not s.has(name):
                    continue
                answered.append(s.df[name].is_not_null().alias(name))
                if group["counted"] is None:
                    chosen.append(_text(s, name).alias(name))
                else:
                    hit = s.df[name].cast(pl.Float64, strict=False) == float(group["counted"]) if s.df[name].dtype.is_numeric() else s.df[name] == group["counted"]
                    chosen.append(pl.select(pl.when(hit).then(pl.lit(label))).to_series().alias(name))
            if not chosen:
                out[q.id] = pl.Series([None] * n, dtype=pl.List(pl.String))
                continue
            some = pl.DataFrame(answered).select(pl.any_horizontal(pl.all())).to_series()
            lists = pl.DataFrame(chosen).select(pl.concat_list(pl.all()).list.drop_nulls().list.unique(maintain_order=True)).to_series()
            out[q.id] = pl.select(pl.when(some).then(lists)).to_series()
    for name in texts:
        values = s.df[name].cast(pl.String).to_list() if s.has(name) else [None] * n
        out[name] = pl.Series([None if v is None else reader.hide_contacts(v) for v in values], dtype=pl.String)
    return pl.DataFrame([c.alias(name) for name, c in out.items()]).filter(keep) if out else pl.DataFrame()


def _text(s: real.Source, name: str) -> pl.Series:
    column = s.df[name]
    convert = float if column.dtype.is_numeric() else str
    return column.replace_strict({convert(k): v for k, v in _labels(s.meta[name]).items()}, default=None, return_dtype=pl.String)


def open_text(key: str, question: str) -> str | None:
    """La pregunta abierta de una codificada: «P9_COD» → «P9»."""
    name = re.sub(r"[_.]?COD(IF\w*)?\d*$", "", question, flags=re.IGNORECASE)
    _, definition, _, _ = _parts(key)
    return name if name != question and any(v.name == name for v in definition.variables) else None
