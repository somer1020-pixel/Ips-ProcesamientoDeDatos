"""Casos de uso de los procesos. Solo para estudios reales: usan todas las preguntas del archivo, no solo las que tienen concepto."""

from typing import Any

import polars as pl
from pydantic import BaseModel, Field

from .. import service
from ..core.waves import period_title
from ..readers.spss import study as real
from ..readers.spss.consent import HIDDEN
from . import excel, questions, request, tables
from .questions import Question

MONTHS = "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE".split()


class Table(BaseModel):
    question: str
    title: str = ""
    name: str = ""
    """Nombre del filtro, por ejemplo «Notas de 6 a 7»."""
    filter: str | None = None
    """Pregunta de notas que filtra; con `low` y `high`, los dos incluidos."""
    low: int = 0
    high: int = 0


class Banner(BaseModel):
    id: str
    base: bool = False


class Process(BaseModel):
    name: str
    tables: list[Table] = Field(min_length=1)
    banners: list[Banner] = []


class ProcessRequest(service.Query):
    processes: list[Process] = Field(min_length=1)
    themes: dict[str, dict[str, str]] = {}
    """Pregunta → etiqueta del código → tema."""
    title: str = ""
    code: str = ""
    analyst: str = ""
    date: str = ""


def catalog(study: str) -> dict[str, Any]:
    return dict(questions=[dict(id=q.id, label=q.label, title=q.title, kind=q.kind, options=q.options, banner=q.kind == "single" and len(q.options) > 1, overall=q.overall) for q in _catalog(study)])


def _catalog(study: str) -> list[Question]:
    if not real.is_real(study):
        raise ValueError("Los procesos usan los archivos de un estudio real.")
    service.dataset(study)
    return questions.catalog(study)


def _data(q: service.Query, wanted: list[Question], texts: list[str] = ()) -> pl.DataFrame:  # type: ignore[assignment]
    """Encuestas del periodo con su peso y las preguntas pedidas, al lado."""
    _, current, *_ = service._periods(q)
    rows = service.period_rows(q, current, q.wave).select("id", "wave", "weight", "denied")
    parts = []
    for wave in current:
        own = rows.filter(pl.col("wave") == wave).rename({c: f"@{c}" for c in ("id", "wave", "weight", "denied")})
        parts.append(pl.concat([own, questions.answers(q.study, wave, wanted, texts)], how="horizontal"))
    return pl.concat(parts).rename({"@weight": "weight"})


def run(req: ProcessRequest) -> list[dict[str, Any]]:
    by_id = {q.id: q for q in _catalog(req.study)}
    used = {x for p in req.processes for t in p.tables for x in (t.question, t.filter) if x} | {b.id for p in req.processes for b in p.banners}
    if unknown := sorted(used - by_id.keys()):
        raise ValueError(f"El proceso pide elementos que ya no existen en el estudio: {', '.join(unknown)}. Quítelos del proceso.")
    df = _data(req, [by_id[x] for x in sorted(used)])
    out = []
    for p in req.processes:
        banners = [(by_id[b.id], b.base) for b in p.banners]
        for i, t in enumerate(p.tables):
            part = df
            if t.filter:
                if by_id[t.filter].kind != "scale":
                    raise ValueError(f"«{t.filter}» no es una pregunta de notas y no puede filtrar.")
                part = df.filter(pl.col(t.filter).is_between(t.low, t.high))
            built = tables.build(part, by_id[t.question], banners, req.themes.get(t.question, {}))
            title = t.title or by_id[t.question].title
            out.append(dict(process=p.name, index=i, name=t.name, empty=built is None) | (built or dict(question=t.question, rows=[], columns=[], base_label="")) |
                       dict(title=f"{p.name.upper().replace(' ', '_')} {title}" if len(req.processes) > 1 else title))
    return out


def workbook(req: ProcessRequest) -> bytes:
    found = [t for t in run(req) if not t["empty"]]
    if not found:
        raise ValueError("Ninguna tabla del proceso tiene casos en este periodo.")
    period = f"{MONTHS[int(req.wave[4:]) - 1]} {req.wave[:4]}" if req.period == "wave" else period_title(req.wave, req.period).upper()
    parts = [req.title, f"Mes Medición: MEDICION {period}" if req.period == "wave" else f"Medición: {period}", f"Código Estudio: {req.code}" if req.code else ""]
    return excel.write(found, " / ".join(p for p in parts if p), req.analyst, req.date)


def coded(req: ProcessRequest) -> bytes:
    """Cada comentario con sus códigos y temas, de las preguntas codificadas que usan los procesos."""
    everything = _catalog(req.study)
    asked = [t.question for p in req.processes for t in p.tables]
    pairs = [(q, text) for q in everything if q.kind == "multi" and q.id in asked and (text := questions.open_text(req.study, q.id))]
    if not pairs:
        raise ValueError("Ningún proceso usa una pregunta abierta codificada. El nombre de la codificada debe ser el de la abierta más «_COD», por ejemplo «P9» y «P9_COD».")
    note = next((q for q in everything if q.overall), None)
    df = _data(req, [*(q for q, _ in pairs), *([note] if note else [])], [t for _, t in pairs])
    rule = real.consent(req.study)
    hide = set(rule.hide) if rule else set()
    sheets = []
    for q, text in pairs:
        codes_hidden = any(h.startswith(q.id) for h in hide)
        rows = df.filter(pl.col(q.id).is_not_null() | pl.col(text).is_not_null())
        most = max([len(x) for x in rows[q.id].to_list() if x is not None], default=0)
        themes = req.themes.get(q.id, {})
        body = []
        for r in rows.iter_rows(named=True):
            no = r["@denied"]
            codes = [] if no and codes_hidden else r[q.id] or []
            pad = [None] * (most - len(codes))
            body.append([r["@id"], f"{r['@wave'][:4]}-{r['@wave'][4:]}", *([HIDDEN if no and note.id in hide else r[note.id]] if note else []), HIDDEN if no and text in hide else r[text], *codes, *pad, *([themes.get(c) for c in codes] + pad if themes else [])])
        head = ["Encuesta", "Ola", *([note.id] if note else []), "Respuesta", *(f"Código {i + 1}" for i in range(most)), *(f"Tema {i + 1}" for i in range(most) if themes)]
        sheets.append((text, head, body))
    return excel.write_coded(sheets)


def form(study: str, content: bytes) -> dict[str, Any]:
    return request.read_form(content, _catalog(study))


def themes(study: str, content: bytes) -> dict[str, Any]:
    return request.read_themes(content, _catalog(study))
