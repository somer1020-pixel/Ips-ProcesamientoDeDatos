"""Agrupa respuestas idénticas y similares y sugiere códigos. Todo ocurre en este servidor."""

import hashlib
from typing import Any

from rapidfuzz import fuzz

from ..core.mapping import normalize

CODEBOOK = [
    dict(code=100, label="Aspectos negativos", parent=None, examples=[]),
    dict(code=110, label="Espera larga", parent=100, examples=["mucho tiempo de espera", "esperé demasiado"]),
    dict(code=120, label="Pocos puntos de atención", parent=100, examples=["pocas cajas abiertas", "había pocas cajas"]),
    dict(code=130, label="No resuelve en una visita", parent=100, examples=["tuve que volver otro día"]),
    dict(code=140, label="Fallas de sistema", parent=100, examples=["el sistema estaba caído"]),
    dict(code=150, label="Falta de información", parent=100, examples=["no me dieron información", "nadie me informó"]),
    dict(code=200, label="Aspectos positivos", parent=None, examples=[]),
    dict(code=210, label="Buen trato", parent=200, examples=["buen trato", "muy buena atención", "muy amable"]),
    dict(code=220, label="Resolución rápida", parent=200, examples=["me resolvieron rápido", "rápido"]),
    dict(code=230, label="Lugar cómodo", parent=200, examples=["lugar cómodo"]),
    dict(code=900, label="Otros", parent=None, examples=[]),
    dict(code=990, label="No responde", parent=None, examples=[]),
]
SUGGESTION_THRESHOLD = 65


def suggest_code(text: str) -> tuple[int | None, int]:
    plain, best, score = normalize(text), None, 0.0
    for item in CODEBOOK:
        for example in item["examples"]:
            s = fuzz.token_set_ratio(plain, normalize(example))
            if s > score:
                best, score = item["code"], s
    return (best, round(score)) if score >= SUGGESTION_THRESHOLD else (None, 0)


def group(texts: list[str], mode: str = "similar", threshold: int = 85) -> list[dict[str, Any]]:
    """mode: similar, identical (ignora mayúsculas, tildes y signos) o none (texto exacto)."""
    counts: dict[str, int] = {}
    for t in texts:
        if t:
            counts[t] = counts.get(t, 0) + 1
    clusters: list[dict[str, Any]] = []
    for text, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        plain = text if mode == "none" else normalize(text)
        hit = next((c for c in clusters if c["plain"] == plain or (mode == "similar" and fuzz.token_sort_ratio(c["plain"], plain) >= threshold)), None)
        if hit:
            hit["texts"].append(text)
            hit["cases"] += count
        else:
            clusters.append(dict(plain=plain, texts=[text], cases=count))
    out = []
    for c in sorted(clusters, key=lambda c: -c["cases"]):
        code, similarity = suggest_code(c["texts"][0])
        out.append(dict(id=hashlib.sha256(c["plain"].encode()).hexdigest()[:12], texts=c["texts"], cases=c["cases"], suggested=code, similarity=similarity))
    return out
