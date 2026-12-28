"""Periodos y comparación de cuestionarios entre olas."""

from typing import Any, Literal

Period = Literal["wave", "q", "m3", "m6", "m12", "ytd"]
"""Ola, trimestre calendario, últimos 3, 6 o 12 meses, y acumulado del año."""


def month_index(wave: str) -> int:
    return int(wave[:4]) * 12 + int(wave[4:]) - 1


def span(wave: str, period: Period) -> tuple[int, int]:
    """Primer y último mes del periodo al que pertenece la ola."""
    end = month_index(wave)
    if period == "wave":
        return end, end
    if period == "ytd":
        return end - end % 12, end
    if period == "q":
        return end - end % 3, end - end % 3 + 2
    return end - int(period[1:]) + 1, end


def _wave(month: int) -> str:
    return f"{month // 12}{month % 12 + 1:02}"


def _between(available: list[str], start: int, end: int) -> list[str]:
    return [w for w in available if start <= month_index(w) <= end]


def resolve_period(available: list[str], wave: str, period: Period) -> list[str]:
    """Olas del periodo. Sus encuestas se juntan y se calculan como una sola base: nunca se promedian resultados."""
    return _between(available, *span(wave, period)) if wave in available else []


def previous_period(available: list[str], wave: str, period: Period) -> tuple[str, list[str]]:
    """Una ola del periodo de comparación y las olas que lo forman. Nunca comparte encuestas con el actual: si no, la prueba no vale."""
    if period == "wave":
        i = available.index(wave)
        return (available[i - 1], [available[i - 1]]) if i else (wave, [])
    start, end = span(wave, period)
    back = 12 if period == "ytd" else end - start + 1
    return _wave(month_index(wave) - back), _between(available, start - back, end - back)


CODES = {"m3": "3M", "m6": "6M", "m12": "1Y", "ytd": "YT"}
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def period_code(wave: str, period: Period) -> str:
    """Seis caracteres que identifican el periodo: 202611, 2026T4, 3M2611. Los usa la web para guardar pesos y entregables."""
    if period == "wave":
        return wave
    return f"{wave[:4]}T{(int(wave[4:]) - 1) // 3 + 1}" if period == "q" else CODES[period] + wave[2:]


def period_title(wave: str, period: Period) -> str:
    if period == "wave":
        return f"ola {wave[:4]}-{wave[4:]}"
    if period == "q":
        return f"T{(int(wave[4:]) - 1) // 3 + 1} {wave[:4]}"
    first, last = (_wave(m) for m in span(wave, period))
    name = lambda w: MONTHS[int(w[4:]) - 1]  # noqa: E731
    return f"{name(first)}{'' if first[:4] == last[:4] else ' ' + first[:4]}–{name(last)} {last[:4]}"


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
