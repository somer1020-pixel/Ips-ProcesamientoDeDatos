"""La ficha comercial y un proceso anterior, leídos para configurar los procesos de un estudio. Todo queda como propuesta editable."""

import io
import re
from difflib import SequenceMatcher
from typing import Any

from openpyxl import load_workbook

from ..core.mapping import normalize
from .questions import Question

BANNER = re.compile(r"^\s*VARIABLE\s+(?:EN\s+)?(?:LA\s+)?BASE\s*[:\n]?\s*(\S.*)$", re.IGNORECASE | re.DOTALL)
BLOCK = re.compile(r"^\s*(PROCESO|CRUCE)\b", re.IGNORECASE)
THEME = re.compile(r"^\d{2,4}\s*[.\-]\s*\S")
MAX_ROWS, MAX_COLUMNS = 20_000, 60


def _open(content: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        return [(s.title, [["" if v is None else str(v).strip() for v in row] for row in s.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLUMNS, values_only=True)]) for s in book.worksheets]
    except Exception as e:
        raise ValueError("El archivo no es un Excel válido (.xlsx).") from e


def _key(text: str) -> str:
    """«P4[{espera}].nota» y «P4_espera_nota» son la misma pregunta."""
    return re.sub(r"[^a-z0-9]", "", normalize(text))


def _similar(a: str, b: str) -> float:
    a, b = re.sub(r"^cl ", "", normalize(a)), re.sub(r"^cl ", "", normalize(b))
    return SequenceMatcher(None, a, b).ratio()


def _find_banner(text: str, questions: list[Question]) -> Question | None:
    able = [q for q in questions if q.kind == "single" and len(q.options) > 1]
    scored = [(max(_similar(text, q.label), _similar(text, q.id)), q.coded, q) for q in able]
    best = max(scored, key=lambda x: (round(x[0], 2), x[1]), default=None)
    return best[2] if best and best[0] >= .8 else None


def _filters(text: str) -> list[tuple[int, int]]:
    """«(6 + 7) / (5) / (1 a 4)» → 1 a 4, 5, 6 a 7."""
    pairs = [[int(n) for n in re.findall(r"\d+", part)] for part in re.findall(r"\(([\d\s+aAyY,\-]+)\)", text)]
    return sorted((min(p), max(p)) for p in pairs if p)


def note_name(low: int, high: int) -> str:
    return f"Notas {low}" if low == high else f"Notas de {low} a {high}"


def read_form(content: bytes, questions: list[Question]) -> dict[str, Any]:
    sheets = _open(content)
    by_key = {_key(q.id): q for q in questions}
    pending: list[str] = []

    def question(text: str) -> Question | None:
        key = _key(text)
        return by_key.get(key + "cod") or by_key.get(key) if key else None

    # Datos del estudio: la celda bajo «Código Estudio».
    code = ""
    for _, rows in sheets:
        for r, row in enumerate(rows[:-1]):
            for c, cell in enumerate(row):
                if not code and _key(cell) == "codigoestudio":
                    code = rows[r + 1][c]
    # Orden del cuestionario: la primera columna trae el código de cada pregunta.
    order: list[Question] = []
    blocks: list[dict[str, Any]] = []
    by_notes: dict[str, list[tuple[int, int]]] = {}
    for _, rows in sheets:
        block: dict[str, Any] | None = None
        listing = any(BLOCK.match(c) for row in rows for c in row[:3]) and any(BANNER.match(c) for row in rows for c in row)
        for row in rows:
            title = next((c for c in row[:3] if BLOCK.match(c)), None) if listing else None
            if title:
                block = dict(name=title.strip(), banners=[], tables=[])
                blocks.append(block)
                continue
            first = row[0] if row else ""
            q = question(first)
            if listing:
                if block is None:
                    continue
                for cell in row:
                    if m := BANNER.match(cell):
                        text = " ".join(m[1].split())
                        if (b := _find_banner(text, questions)) is None:
                            pending.append(f"Banner «{text}»: ninguna variable con dos o más categorías se llama así.")
                        elif b not in block["banners"]:
                            block["banners"].append(b)
                if q and q not in block["tables"]:
                    block["tables"].append(q)
                elif first and not q and re.match(r"^P\w*\d", first):
                    pending.append(f"{block['name']}: la pregunta «{first}» no está en el estudio.")
                continue
            if q and q not in order:
                order.append(q)
            elif first and not q and re.fullmatch(r"[A-Z]{1,3}_?\d[\w.\[\]{}]*", first):
                pending.append(f"La pregunta «{first}» no está en el estudio o es un texto sin codificar.")
            for cell in row:
                if "nota" in normalize(cell) and (pairs := _filters(cell)):
                    for word in re.findall(r"[A-Z]{1,3}\d[\w.]*", cell):
                        if (o := question(word)) and o.kind == "multi":
                            by_notes[o.id] = pairs
                        elif not o:
                            pending.append(f"«{word}» se pide por notas, pero no está codificada en la base.")
    overall = next((q for q in questions if q.overall), None)
    if by_notes and overall is None:
        pending.append("Las abiertas se piden por notas y no hay una satisfacción general asociada en Mapeo.")

    def expand(q: Question) -> list[dict[str, Any]]:
        if q.id not in by_notes or overall is None:
            return [dict(question=q.id)]
        return [dict(question=q.id, name="TOTAL"), *(dict(question=q.id, name=note_name(*p), filter=overall.id, low=p[0], high=p[1]) for p in by_notes[q.id])]

    processes, used = [], []
    for b in blocks:
        for x in b["banners"]:
            if x not in used:
                used.append(x)
    for b in blocks:
        chosen = b["tables"] or [*(q for q in questions if _key(q.id).startswith("medicion") and q.kind == "single"), *order, *(q for q in used if q not in order)]
        # Con un solo corte se muestra su base; con varios, desde el segundo: el primero ya sigue a Total.
        cross = b["name"].upper().startswith("CRUCE")
        processes.append(dict(name=b["name"].capitalize() if cross else "Total", file="Proceso cruces" if cross else "Proceso total", tables=[t for q in chosen for t in expand(q)],
                              banners=[dict(id=x.id, base=i > 0 or len(b["banners"]) == 1) for i, x in enumerate(b["banners"])]))
    processes = [p for p in processes if p["tables"]]
    if not processes:
        raise ValueError("No se reconoce la ficha: falta una hoja con «PROCESO» o «CRUCE» y sus banners («VARIABLE EN BASE …»), o ninguna pregunta coincide con el estudio.")
    return dict(code=code, processes=processes, pending=list(dict.fromkeys(pending)))


def read_themes(content: bytes, questions: list[Question]) -> dict[str, Any]:
    """Temas de un proceso ya entregado: una fila «010.TEMA» y debajo sus códigos."""
    multi = [q for q in questions if q.kind == "multi"]
    themes: dict[str, dict[str, str]] = {}
    for _, rows in _open(content):
        q: Question | None = None
        theme = ""
        for row in rows:
            text = row[0] if row else ""
            if not text:
                continue
            title = text.split(" | ")[0]
            found = next((x for x in multi if _key(text) == _key(x.label) or _key(title) == _key(x.id)), None)
            if found:
                q, theme = found, ""
            elif q is None or normalize(text).startswith(("tabla", "filtro", "base")):
                continue
            elif normalize(text).startswith(("analista", "fecha", "home")):
                q = None
            elif option := next((o for o in q.options if normalize(o) == normalize(text)), None):
                if theme:
                    themes.setdefault(q.id, {})[option] = theme
            elif THEME.match(text):
                theme = text
    if not themes:
        raise ValueError("No se encontraron temas. El archivo debe ser un proceso con filas como «010.TEMA» y sus códigos debajo, de una pregunta codificada de este estudio.")
    return dict(themes=themes)
