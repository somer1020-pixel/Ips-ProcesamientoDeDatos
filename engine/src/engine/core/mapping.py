"""Sugerencias de concepto por parecido de etiqueta. La confianza ordena el trabajo, nunca aprueba."""

import unicodedata

from rapidfuzz import fuzz

CONCEPTS: dict[str, dict[str, tuple[str, list[str]]]] = {
    "CEX": {
        "cex.satisfaction_overall": ("Satisfacción general", ["satisfacción general con el servicio"]),
        "cex.nps": ("Recomendación (NPS)", ["probabilidad de recomendar la empresa"]),
        "cex.ces": ("Esfuerzo del cliente", ["facilidad para resolver su necesidad"]),
        "cex.attribute": ("Atributo", ["satisfacción con el aspecto de la visita"]),
        "cex.journey_stage": ("Etapa del recorrido", ["motivo principal de la visita"]),
        "cex.channel": ("Canal", ["canal de atención"]),
        "cex.retention": ("Permanencia", ["seguirá siendo cliente"]),
        "cex.verbatim": ("Comentario abierto", ["comentario sobre su experiencia"]),
        "cex.problem": ("Problemas", ["problema durante la visita"]),
    },
    "BHT": {
        "bht.tom": ("Top of Mind", ["primera marca que menciona"]),
        "bht.spontaneous": ("Conocimiento espontáneo", ["otras marcas mencionadas"]),
        "bht.aided": ("Conocimiento ayudado", ["marca conocida con ayuda"]),
        "bht.consideration": ("Consideración", ["consideración de la marca"]),
        "bht.trial": ("Prueba", ["ha probado la marca"]),
        "bht.usage": ("Uso", ["uso actual de la marca"]),
        "bht.preference": ("Preferencia", ["marca preferida"]),
    },
}
COMMON: dict[str, tuple[str, list[str]]] = {
    "class.sex": ("Sexo", ["sexo"]),
    "class.age": ("Tramo de edad", ["tramo de edad"]),
    "class.zone": ("Zona", ["zona geográfica"]),
}
THRESHOLD = 60


def normalize(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    return " ".join("".join(c if c.isalnum() else " " for c in plain).split())


def concepts_for(module: str) -> dict[str, str]:
    return {k: v[0] for k, v in {**CONCEPTS[module], **COMMON}.items()}


def suggest(module: str, label: str) -> tuple[str | None, int]:
    best, score = None, 0.0
    for concept, (_, examples) in {**CONCEPTS[module], **COMMON}.items():
        for example in examples:
            s = fuzz.token_sort_ratio(normalize(label), normalize(example))
            if s > score:
                best, score = concept, s
    return (best, round(score)) if score >= THRESHOLD else (None, round(score))
