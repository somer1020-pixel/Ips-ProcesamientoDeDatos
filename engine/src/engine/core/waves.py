"""Periodos y comparación de cuestionarios entre olas."""

from typing import Any, Literal

Period = Literal["wave", "ytd", "m3", "m6", "m12"]


def month_index(wave: str) -> int:
    return int(wave[:4]) * 12 + int(wave[4:]) - 1


def resolve_period(available: list[str], wave: str, period: Period) -> list[str]:
    """Olas que forman el periodo. Los promedios móviles agrupan casos (regla por confirmar)."""
    if wave not in available:
        return []
    if period == "wave":
        return [wave]
    if period == "ytd":
        return [w for w in available if w[:4] == wave[:4] and w <= wave]
    span = int(period[1:])
    end = month_index(wave)
    return [w for w in available if end - span < month_index(w) <= end]


def compare_questionnaires(old: dict[str, Any], new: dict[str, Any], scored: set[str] | None = None) -> list[dict[str, Any]]:
    """Diferencias entre dos cuestionarios. La sugerencia nunca se aplica sola. `scored` limita qué preguntas son notas con escala."""
    out: list[dict[str, Any]] = []

    def add(names: list[str], kind: str, title: str, before: str, now: str, suggestion: str, note: str) -> None:
        key = f"{kind}:{'+'.join(names)}:{before}:{now}"
        out.append(dict(key=key, kind=kind, title=title, before=before, now=now, suggestion=suggestion, note=note, names=names))

    old_q, new_q = old["questions"], new["questions"]
    gone = [k for k in old_q if k not in new_q]
    added = [k for k in new_q if k not in old_q]
    renamed: dict[str, str] = {}
    for a in gone:
        for b in added:
            if b not in renamed.values() and old_q[a] == new_q[b]:
                renamed[a] = b
                break

    for k in old_q:
        if k not in new_q:
            continue
        o, n = old_q[k], new_q[k]
        if o.get("scale") != n.get("scale") and (scored is None or k in scored):
            add([k], "scale_changed", "Escala modificada", f"{k} {o['text']}, escala {o['scale']}",
                f"{k} {n['text']}, escala {n['scale']}", "New", "nueva. El cambio de escala marca un quiebre de serie.")
        elif o.get("options") != n.get("options"):
            fmt = lambda q: ", ".join(f"{c} = {t}" for c, t in q["options"].items())  # noqa: E731
            grows = o.get("options", {}).items() <= n.get("options", {}).items()
            add([k], "codes_changed", "Opciones agregadas" if grows else "Códigos cambiados", f"{k}: {fmt(o)}", f"{k}: {fmt(n)}", "Equivalent" if grows else "Recode",
                "equivalente. Las opciones anteriores no cambian." if grows else "recodificar. Las mismas opciones llevan otro código.")
        elif o["text"] != n["text"]:
            add([k], "text_changed", "Texto modificado", o["text"], n["text"], "", "revisar. El texto puede cambiar el resultado.")
    for code, name in new["brands"].items():
        if code not in old["brands"]:
            add([code], "brand_added", "Marca agregada", "Sin registro", f"{name}, código maestro {code}", "New",
                "nueva. En las olas anteriores figura como «No se preguntó».")
    for code, name in old["brands"].items():
        if code not in new["brands"]:
            add([code], "brand_removed", "Marca retirada", f"{name}, código maestro {code}", "Sin registro", "Discontinued",
                "discontinuada. La historia se conserva.")
    for a, b in renamed.items():
        add([a, b], "renamed", "Variable renombrada", a, b, "Equivalent", "equivalente. Texto y opciones idénticos.")
    for a in gone:
        if a not in renamed:
            add([a], "question_removed", "Pregunta eliminada", f"{a} {old_q[a]['text']}", "Sin registro", "Discontinued", "discontinuada.")
    for b in added:
        if b not in renamed.values():
            add([b], "question_added", "Pregunta agregada", "Sin registro", f"{b} {new_q[b]['text']}", "New", "nueva.")
    return out
