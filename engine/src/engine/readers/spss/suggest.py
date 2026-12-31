"""Sugerencias para archivos reales, por nombre, etiqueta y escala. Ninguna se aplica sin aprobación."""

import re
from typing import Any

from ...core.mapping import normalize

CONCEPTS = {
    "core.id": "Identificador de la encuesta", "core.date": "Fecha de la encuesta", "core.weight": "Peso existente",
    "cex.satisfaction_overall": "Satisfacción general", "cex.nps": "Recomendación (NPS)", "cex.ces": "Esfuerzo del cliente", "cex.attribute": "Atributo",
    "cex.channel": "Canal", "cex.journey_stage": "Etapa o motivo", "cex.verbatim": "Comentario abierto",
    "class.sex": "Sexo", "class.age": "Tramo de edad", "class.zone": "Zona",
}
"""Concepto → columna interna."""
COLUMNS = {"cex.satisfaction_overall": "sat", "cex.nps": "nps", "cex.ces": "ces", "cex.channel": "channel", "cex.journey_stage": "reason",
           "class.sex": "sex", "class.age": "age", "class.zone": "zone"}
MAX_ATTRIBUTES = 30
SCALES = {"cex.satisfaction_overall", "cex.nps", "cex.ces", "cex.attribute"}

_ID = re.compile(r"^(id|folio|serial|respondent serial|respondent id|respid|resp id|sbjnum|record|id encuesta|id caso|idencuesta|numero encuesta|n encuesta|uuid)$")
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("core.weight", re.compile(r"\b(peso|pond|ponderador|ponderacion|factor|weight|wgt|expansion)\b"), "num"),
    ("cex.nps", re.compile(r"\b(nps|recom[ei]\w*)\b"), "scale"),
    ("cex.satisfaction_overall", re.compile(r"satisf\w*.*\b(general|global)|\b(general|global)\w*\b.*satisf|\bcsat\b"), "scale"),
    ("cex.ces", re.compile(r"\b(ces|facil|facilidad|esfuerzo)\b"), "scale"),
    ("class.sex", re.compile(r"\b(sexo|genero)\b"), "cat"),
    ("class.age", re.compile(r"\b(edad|tramo etario|rango etario)\b"), "cat"),
    ("class.zone", re.compile(r"\b(zona|macrozona|region)\b"), "cat"),
    ("cex.channel", re.compile(r"\bcanal\b"), "cat"),
    ("cex.verbatim", re.compile(r"\b(comentarios?|por que|razon|razones|sugerencias?|motivo)\b"), "text"),
]


def battery(name: str) -> str | None:
    """P4_1 → P4. Sin número final no hay batería."""
    m = re.match(r"^(.*?\D)[_.\s-]?\d+$", name)
    m2 = re.match(r"^(.+?)[_.\-\[{(]+\w+[\])}]*$", name)
    found = (m2 or m).group(1).rstrip("_.-") if (m2 or m) else None
    return None if found and found.upper() in ("P", "Q") else found  # P3 y P27 son dos preguntas, no una batería


def short_names(labels: list[str]) -> list[str]:
    """Quita el enunciado que comparten todas las preguntas de una batería, sin cortar palabras."""
    if len(labels) < 2:
        return labels
    words = [x.split() for x in labels]
    head = 0
    while all(len(w) > head + 1 for w in words) and len({w[head] for w in words}) == 1:
        head += 1
    tail = 0
    while all(len(w) - head > tail + 1 for w in words) and len({w[-1 - tail] for w in words}) == 1:
        tail += 1
    out = [" ".join(w[head: len(w) - tail]).strip(" -–:.,;¿?") for w in words]
    out = [o[:1].upper() + o[1:] for o in out]
    return out if all(out) and len(set(out)) == len(out) else labels


def _fits(kind: str, v: dict[str, Any]) -> bool:
    match kind:
        case "scale":
            return v["low"] is not None and v["high"] - v["low"] >= 3
        case "cat":
            return 2 <= len(v["options"]) and (v["kind"] == "text" or v.get("labeled", False))
        case "text":
            return v["kind"] == "text" and not v.get("labeled", False)
        case _:
            return v["kind"] == "num"


def suggest(variables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Un solo candidato por concepto; las baterías de notas se proponen como atributos."""
    found: dict[str, tuple[str, int, str]] = {}
    taken: set[str] = set()
    usable = [v for v in variables if not v["personal"] and not v.get("contact") and not v["empty"] and not v.get("part")]
    for concept, pattern, kind in [("core.id", _ID, "any"), ("core.date", re.compile(r"\b(fecha|date|datacollection)\b"), "any"), *_RULES]:
        best: tuple[int, dict[str, Any]] | None = None
        for v in usable:
            if v["name"] in taken or (concept == "core.date") != (v["kind"] == "date"):
                continue
            by_name = bool(pattern.search(normalize(v["name"])))
            score = 95 if by_name else 80 if pattern.search(normalize(v["label"])) else 0
            if not score or (kind != "any" and not _fits(kind, v)):
                continue
            if concept == "cex.ces" and any("satisfech" in normalize(text) for _, text in v["options"]):
                continue  # «Facilidad de uso», de muy insatisfecho a muy satisfecho: es satisfacción, no esfuerzo
            if concept == "cex.nps":
                score += 10 if v["high"] == 10 else -15
            if best is None or score > best[0]:
                best = score, v
        if best:
            taken.add(best[1]["name"])
            found[best[1]["name"]] = concept, min(best[0], 95), best[1]["label"]
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for v in usable:
        if v["name"] not in taken and _fits("scale", v) and (b := v.get("battery") or battery(v["name"])):
            groups.setdefault((b, v["low"], v["high"]), []).append(v)
    room = MAX_ATTRIBUTES
    for members in groups.values():
        if 2 <= len(members) <= room:
            room -= len(members)
            for v, name in zip(members, short_names([m["label"] for m in members])):
                found[v["name"]] = "cex.attribute", 75, name
    out = []
    for v in variables:
        concept, confidence, alias = found.get(v["name"], (None, 0, v["label"]))
        low, high = (0, 10) if concept == "cex.nps" and v["high"] == 10 else (v["low"], v["high"])
        out.append(dict(name=v["name"], label=v["label"], alias=alias, concept=concept, confidence=confidence, low=low, high=high,
                        kind=v["kind"], options=v["options"], suspects=v.get("suspects", []), personal=v["personal"] or bool(v.get("contact")), empty=v["empty"], battery=v.get("battery") or battery(v["name"]) or ""))
    return out
