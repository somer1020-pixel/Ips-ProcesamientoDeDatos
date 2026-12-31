"""Lee un estudio de Dimensions (UNICOM Intelligence) sin tenerlo instalado: el .mdd es XML y el .ddf es una base SQLite.

Los casos están en una tabla por nivel: L1 tiene una fila por encuesta y cada grilla o loop, una fila por iteración.
`:P0` identifica la fila y `:P1` la fila del nivel superior. `LevelId` es la categoría o el número de la iteración.
El sufijo de cada columna indica su tipo. Las categorías se guardan con un número que asigna cada .mdd: aquí nunca
se usa como código, porque puede cambiar de una ola a otra.
"""

import datetime as dt
import re
import shutil
import sqlite3
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from itertools import product
from pathlib import Path
from typing import Any

import polars as pl

from ...core.mapping import normalize
from ..spss.reader import describe, save, special
from .database import DAMAGED, Database, open_database

EPOCH = dt.datetime(1899, 12, 30)
MAX_COLUMNS = 100_000
MAX_BYTES = 4 << 30
NO_ANSWER_NAMES = {"dk", "ref", "na", "dontknow", "refused", "noanswer"}
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
SYSTEM = ("respondent", "datacollection", "datacleaning", "dataqualitycontrol")
MISMATCH = "El MDD y el DDF no corresponden al mismo estudio o a la misma versión"

Row = tuple[int, tuple[str, ...]]
"""Posición del caso e iteración en cada nivel."""


@dataclass(frozen=True)
class Category:
    name: str
    label: str
    value: int | None
    """Número de la categoría en este .mdd."""
    factor: str | None
    native: str | None
    other: int | None = None
    """El .mdd numera también la opción dentro de su lista («lsNotas._10»), pero los casos suelen usar la de la pregunta («_10»)."""
    full: str = ""


@dataclass(eq=False)
class Loop:
    name: str
    parent: "Loop | None"
    node: ET.Element
    fields: dict[str, ET.Element] = field(default_factory=dict)


def _tag(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1].lower() if isinstance(e.tag, str) else ""


def _parse(path: Path) -> ET.Element:
    raw = path.read_bytes()
    if b"<!ENTITY" in raw or b"<!DOCTYPE" in raw:
        raise ValueError("El archivo MDD tiene una estructura no admitida.")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        pass
    # Dimensions puede guardar caracteres de control pegados desde otros programas, que XML no admite.
    clean = re.sub(rb"&#(x0*(?:[0-8bcef]|1[0-9a-f])|0*(?:[0-8]|1[1245-9]|2\d|3[01]));", b"", raw, flags=re.IGNORECASE)
    if not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        clean = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", clean)
    try:
        return ET.fromstring(clean)
    except ET.ParseError as e:
        raise ValueError("El archivo MDD no se puede leer. Ábralo en Dimensions y guárdelo otra vez.") from e


class Questionnaire:
    """Estructura del .mdd: variables por nivel, etiquetas y categorías."""

    def __init__(self, path: Path):
        root = _parse(path)
        self.ids: dict[str, ET.Element] = {}
        self.top = Loop("", None, root)
        self.loops: list[Loop] = []
        self.numbers: dict[str, int] = {}
        self.names: dict[int, str] = {}
        sections = [e for e in root.iter() if _tag(e) in ("definition", "design", "system")]
        if not any(_tag(e) == "design" for e in sections):
            raise ValueError("El archivo MDD no tiene un cuestionario de Dimensions.")
        # Una referencia siempre apunta a la definición, aunque el diseño repita el identificador.
        for section in sorted(sections, key=lambda e: _tag(e) != "definition"):
            for e in section.iter():
                if e.get("id") and not e.get("ref"):
                    self.ids.setdefault(e.get("id", ""), e)
        languages = next((e for e in root.iter() if _tag(e) == "languages"), None)
        self.language = (languages.get("base") or "").lower() if languages is not None else ""
        for e in root.iter():
            if _tag(e) == "categoryid" and (e.get("value") or "").lstrip("-").isdigit():
                name, value = e.get("name") or "", int(e.get("value") or 0)
                self.numbers[name.lower()] = value
                self.names.setdefault(value, name)
        for section in sections:
            if _tag(section) != "definition":
                self._walk(section, "", self.top, 0)

    def _reference(self, e: ET.Element) -> ET.Element | None:
        for key, value in e.attrib.items():
            if "ref" in key.lower() and (found := self.ids.get(value.lstrip("#"))) is not None and found is not e:
                return found
        return None

    def _walk(self, container: ET.Element, prefix: str, owner: Loop, depth: int) -> None:
        if depth > 60:
            raise ValueError("El archivo MDD tiene una estructura no admitida.")
        for e in container:
            tag, name = _tag(e), e.get("name") or ""
            if tag == "variable":
                owner.fields.setdefault((prefix + name).lower(), e)
            elif tag in ("loop", "grid", "array"):
                loop = Loop(prefix + name, owner, e)
                self.loops.append(loop)
                self._walk(e if any(_tag(x) in ("class", "fields") for x in e) else self._reference(e) or e, "", loop, depth + 1)
            elif tag == "class":
                own = "" if not name or name.startswith("@") else name + "."
                self._walk(e if len(e) else self._reference(e) or e, prefix + own, owner, depth + 1)
            elif tag == "fields":
                self._walk(e, prefix, owner, depth + 1)

    def label(self, e: ET.Element | None) -> str:
        """Texto en el idioma base; el de la pregunta antes que el de otros contextos."""
        for source in (e, self._reference(e) if e is not None else None):
            if source is None:
                continue
            best: tuple[tuple[bool, bool], str] | None = None
            for labels in (x for x in source if _tag(x) == "labels"):
                for t in labels:
                    text = " ".join(re.sub(r"<[^<>]*>", " ", "".join(t.itertext())).split())
                    if not text:
                        continue
                    context = (t.get("context") or labels.get("context") or "").lower()
                    rank = (t.get(LANG, "").lower() == self.language, context in ("question", "label", ""))
                    if best is None or rank > best[0]:
                        best = rank, text
            if best:
                return best[1]
        return ""

    def single(self, e: ET.Element | None) -> bool:
        definition = self._reference(e) if e is not None else None
        return any(x is not None and x.get("max") == "1" for x in (e, definition))

    def categories(self, e: ET.Element | None) -> list[Category]:
        if e is None:
            return []
        for source in (e, self._reference(e)):
            if source is not None and (found := [c for x in source if _tag(x) == "categories" for c in self._expand(x, "", 0)]):
                unique: dict[str, Category] = {}
                for c in found:
                    if (same := unique.get(c.name.lower())) and same.value != c.value:  # dos listas con la misma opción
                        c = replace(c, name=c.full)
                    unique.setdefault(c.name.lower(), c)
                return list(unique.values())
        return []

    def _expand(self, e: ET.Element, prefix: str, depth: int, own: bool = False) -> Iterator[Category]:
        """Aplana las sublistas y sigue las listas compartidas. `own`: la sublista no comparte nombres con la pregunta."""
        if depth > 20:
            return
        members = [x for x in e if _tag(x) in ("category", "categories")]
        if not members and (shared := self._reference(e)) is not None:
            yield from self._expand(shared, prefix, depth + 1, own)
        for x in members:
            name = x.get("name") or ""
            if _tag(x) == "categories":
                yield from self._expand(x, f"{prefix}{name}." if name and not name.startswith("@") else prefix, depth + 1, own=x.get("global-name-space") == "0")
                continue
            properties = {(p.get("name") or "").lower(): p.get("value") for p in x.iter() if _tag(p) == "property"}
            plain, inside = self.numbers.get(name.lower()), self.numbers.get((prefix + name).lower())
            first, second = (inside, plain) if own else (plain, inside)
            value = second if first is None else first
            native = properties.get("nativevalue") or properties.get("value")
            yield Category(name, self.label(x) or name, value, x.get("factor-value") or x.get("factor"), native, second if second != value else None, prefix + name)

    def loop(self, parent: Loop | None, name: str) -> Loop | None:
        inside = [x for x in self.loops if x.parent is parent] if parent else []
        wanted = name.lower()
        exact = [x for x in inside if x.name.lower() == wanted]
        near = exact or [x for x in inside if x.name.lower().endswith("." + wanted) or wanted.endswith("." + x.name.lower())]
        return near[0] if len(near) == 1 else None


def _by_value(categories: list[Category]) -> dict[int | None, Category]:
    return {c.other: c for c in categories if c.other is not None} | {c.value: c for c in categories if c.value is not None}


def state_of(c: Category) -> str | None:
    return special(c.label) or ("no_answer" if c.name.strip("_").lower() in NO_ANSWER_NAMES else None)


def _whole(text: str | None) -> int | None:
    m = re.fullmatch(r"\s*([+-]?\d+)(?:\.0+)?\s*", text or "")
    return int(m[1]) if m else None


def _label_numbers(valid: list[Category]) -> list[int | None]:
    """«0 Nada probable», «1», …, «10 Muy probable». Un tramo como «18 a 24» no es una nota."""
    alone = sum(_whole(c.label) is not None for c in valid)
    found = [re.match(r"\s*(\d+)(?!\d)(\s*$|\s*[-–=.:)]\s*(?!\d)|\s+(?!(?:a|y|o|hasta)\b)\D)", c.label, re.IGNORECASE) for c in valid]
    return [int(m[1]) if m and 2 * alone >= len(valid) else None for m in found]


WORDS = {w: i for words in ("cero uno dos tres cuatro cinco seis siete ocho nueve diez", "zero one two three four five six seven eight nine ten") for i, w in enumerate(words.split())}


def _only(text: str) -> int | None:
    found = re.findall(r"\d+", text)
    return int(found[0]) if len(found) == 1 else None


def _first(text: str) -> int | None:
    m = re.match(r"\W{0,3}(\d+)", text)
    return int(m[1]) if m else None


def _word(text: str) -> int | None:
    found = [WORDS[w] for w in normalize(text).split() if w in WORDS]
    return found[0] if len(found) == 1 else None


def _strict_name(name: str) -> int | None:
    m = re.fullmatch(r"[A-Za-z_]{0,3}?(\d{1,6})", name)
    return int(m[1]) if m else None


def _last(name: str) -> int | None:
    m = re.search(r"(\d+)$", name)
    return int(m[1]) if m else None


def _distinct(codes: list[int | None]) -> bool:
    return None not in codes and len(set(codes)) == len(codes)


def _scale(codes: list[int | None], gaps: int = 0) -> bool:
    """Notas seguidas, como 0 a 10. Descarta tramos como «18 a 24». `gaps`: opciones sin número que se toleran."""
    found = [c for c in codes if c is not None]
    return len(found) >= 3 and len(set(found)) == len(found) == max(found) - min(found) + 1 and len(codes) - len(found) <= gaps


def _codes(valid: list[Category]) -> list[int | None] | None:
    labels, names = [c.label for c in valid], [c.name for c in valid]
    loose = [[f(x) for x in texts] for texts, f in ((labels, _first), (labels, _only), (labels, _word), (names, _only), (names, _last), (names, _word))]
    strict = [_strict_name(n) for n in names]
    if _distinct(numbers := _label_numbers(valid)):
        return numbers
    # Una escala escrita en las etiquetas manda sobre el orden que lleven los nombres (_1 = «0.- Nada probable»).
    for codes in loose[:3]:
        if _scale(codes):
            return codes
    if _distinct(strict):
        return strict
    for codes in loose[3:]:
        if _scale(codes):
            return codes
    for texts in ([c.native for c in valid], [c.factor for c in valid]):
        if _distinct(codes := [_whole(t) for t in texts]):
            return codes
    # «Rechaza responder» entre las notas: queda fuera de la escala, como código especial por confirmar.
    return next((codes for codes in (*loose[:3], strict, *loose[3:]) if _scale(codes, gaps=min(3, (len(valid) - 1) // 2))), None)


def numbering(categories: list[Category]) -> dict[str, int] | None:
    """Nombre → código. Usa el número escrito en la etiqueta, el nombre, la propiedad de valor o el factor.

    Si ninguno sirve no hay código: la variable queda como texto, con el nombre de cada categoría.
    """
    valid = [c for c in categories if not state_of(c)]
    codes = _codes(valid) if valid else None
    if codes is None:
        return None
    out = {c.name: n for c, n in zip(valid, codes) if n is not None}
    for c in categories:
        if c.name not in out:
            own = _strict_name(c.name) if state_of(c) else None
            out[c.name] = own if own is not None and own not in out.values() else next(n for n in range(99, -10_000, -1) if n not in out.values())
    return out


def _number(value: Any, name: str) -> float | None:
    if value is None or isinstance(value, str) and value.strip().lower() in ("", "null"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name}: el DDF guarda un valor que no es numérico.") from e


def _chosen(value: Any, name: str) -> list[int] | None:
    """Categorías elegidas: un número o «;1;5;». Nulo, -1 y vacío: sin respuesta."""
    if value is None:
        return None
    if type(value) is int:
        return None if value == -1 else [value]
    try:
        found = [int(float(x)) for x in re.split(r"[;,\s{}]+", str(value)) if x and x.lower() != "null"]
    except ValueError as e:
        raise ValueError(f"{name}: el DDF guarda las categorías en un formato que esta versión no reconoce.") from e
    return [x for x in found if x != -1] or None


@dataclass
class Level:
    table: str
    loop: Loop | None
    title: str
    path: list["Level"]
    """Desde el primer loop hasta este."""
    rows: list[Row] = field(default_factory=list)
    keys: dict[Any, Row] = field(default_factory=dict)
    iterations: list[tuple[str, str]] = field(default_factory=list)
    """Nombre y etiqueta."""
    columns: list[str] = field(default_factory=list)


class _Reader:
    def __init__(self, questionnaire: Questionnaire, db: Database):
        self.q, self.db = questionnaire, db
        self.variables: list[dict[str, Any]] = []
        self.columns: list[pl.Series] = []
        self.taken: set[str] = set()
        self.unknown: list[str] = []
        self.sets: dict[str, dict[str, Any]] = {}
        self.unread: list[str] = []
        self.statuses: dict[str, int] | None = None
        self.cases = 0

    def query(self, table: str, columns: list[str]) -> list[tuple]:
        return self.db.rows(table, columns, order=self._keys(table))

    def _keys(self, table: str) -> list[str]:
        """De la encuesta a la fila: «:P2», «:P1», «:P0». A veces «:P0» solo numera las filas de cada encuesta, por eso se usan todas."""
        return sorted((c for c in self.db.columns(table) if re.fullmatch(r":P\d+", c)), key=lambda c: -int(c[2:]))

    def run(self) -> None:
        tables = self.db.tables()
        if not {"L1", "Levels"} <= tables:
            raise ValueError("El archivo DDF no tiene las tablas de Dimensions (L1 y Levels).")
        info = {str(r[0]): (str(r[1] or ""), str(r[2] or "")) for r in self.db.rows("Levels", ["TableName", "ParentName", "DSCTableName"])}
        levels = {"L1": Level("L1", self.q.top, "", [])}
        self.cases = len(rows := self.query("L1", [":P0"]))
        if not self.cases:
            raise ValueError("El archivo no tiene casos.")
        levels["L1"].rows = [(i, ()) for i in range(self.cases)]
        levels["L1"].keys = {key: row for key, row in zip(rows, levels["L1"].rows)}
        pending = [t for t in info if t != "L1" and t in tables]
        while pending:
            ready = [t for t in pending if info[t][0] in levels]
            if not ready:
                raise ValueError("El archivo DDF tiene niveles sin un nivel superior. Expórtelo otra vez desde Dimensions.")
            for t in ready:
                parent = levels[info[t][0]]
                level = Level(t, self.q.loop(parent.loop, info[t][1]), info[t][1], list(parent.path))
                level.path.append(level)
                self._open(level, parent)
                levels[t] = level
                pending.remove(t)
        for level in levels.values():
            level.columns = self.db.columns(level.table)
        self._same_study(levels["L1"])
        for level in levels.values():
            self._read(level)

    def _same_study(self, top: Level) -> None:
        names = [c.rsplit(":", 1)[0].lower() for c in top.columns if ":" in c and not c.startswith((":", "LevelId:"))]
        own = [n for n in names if not n.startswith(SYSTEM)]
        if own and sum(self._node(top, n)[1] for n in own) * 2 < len(own):
            raise ValueError(f"{MISMATCH}: la mayoría de las variables del DDF no está en el MDD.")

    def _open(self, level: Level, parent: Level) -> None:
        """Ubica cada fila: a qué caso pertenece y qué iteración es."""
        categories = self.q.categories(level.loop.node) if level.loop else []
        by_value = _by_value(categories)
        found: dict[str, str] = {}
        ident = next((c for c in self.db.columns(level.table) if c.startswith("LevelId:")), None)  # «LevelId:L» o, en un loop de categorías, «LevelId:C1»
        if ident is None:
            raise ValueError(f"{level.title}: el DDF no identifica sus iteraciones. Expórtelo otra vez desde Dimensions.")
        keys = self._keys(level.table)
        last = {k[-1]: k for k in parent.keys} if len({k[-1] for k in parent.keys}) == len(parent.keys) else {}
        for *found_key, item in self.query(level.table, [*keys, ident]):
            key, above = tuple(found_key), tuple(found_key[:-1])
            if above not in parent.keys and above:  # el nivel solo guarda la fila superior, no toda la ruta
                above = last.get(above[-1], above)
            if above not in parent.keys or key in level.keys:
                raise ValueError(f"{level.title}: el DDF tiene filas sin su encuesta o repetidas. Expórtelo otra vez desde Dimensions.")
            value = _chosen(item, level.title)
            if value is None or len(value) != 1:
                raise ValueError(f"{level.title}: el DDF tiene una iteración sin identificar.")
            if categories:
                name = by_value[value[0]].name if value[0] in by_value else self.q.names.get(value[0])
                if name is None:
                    raise ValueError(f"{MISMATCH}: {level.title} tiene la iteración {value[0]}, que no existe en el MDD.")
            else:
                name = str(value[0])
            found.setdefault(name, name)
            case, above_items = parent.keys[above]
            row = case, (*above_items, name)
            level.rows.append(row)
            level.keys[key] = row
        if len(set(level.rows)) != len(level.rows):
            raise ValueError(f"{level.title}: una encuesta tiene dos veces la misma iteración.")
        listed = {c.name: c.label for c in categories}
        extra = {k: v for k, v in found.items() if k not in listed}
        level.iterations = [*listed.items(), *(sorted(extra.items(), key=lambda x: int(x[0])) if not categories else extra.items())]

    def _node(self, level: Level, name: str) -> tuple[ET.Element | None, bool]:
        """Variable del .mdd y si existe. Un «Otro, ¿cuál?» se reconoce por la pregunta que lo contiene."""
        fields = level.loop.fields if level.loop else {}
        node = fields.get(name.lower())
        return node, node is not None or "." in name and name.lower().rsplit(".", 1)[0] in fields

    def _read(self, level: Level) -> None:
        wanted = []
        for c in level.columns:
            name, _, suffix = c.rpartition(":")
            if not name or name == "LevelId":
                continue
            if suffix not in ("L", "D", "X", "T", "B", "S") and not re.fullmatch(r"C\d*", suffix):
                self.unread.append(name)
                continue
            wanted.append((c, name, suffix))
        cells = len(wanted)
        for x in level.path:
            cells *= max(1, len(x.iterations))
        if len(self.variables) + cells > MAX_COLUMNS:
            raise ValueError(f"El estudio supera {MAX_COLUMNS} columnas al abrir sus grillas y loops. Exporte solo las variables que necesita.")
        several = len(wanted) > 1
        for start in range(0, len(wanted), 200):
            part = wanted[start:start + 200]
            rows = self.query(level.table, [c for c, _, _ in part])
            for i, (_, name, suffix) in enumerate(part):
                self._variable(level, name, suffix, [r[i] for r in rows], several)

    def _variable(self, level: Level, name: str, suffix: str, raw: list[Any], several: bool) -> None:
        node, known = self._node(level, name)
        full = ".".join([*(x.title for x in level.path), name])
        if not known and not full.lower().startswith(SYSTEM):
            self.unknown.append(full)
        label = self.q.label(node)
        if node is None and known:
            head, tail = name.rsplit(".", 1)
            label = f"{self.q.label(self._node(level, head)[0]) or head} ({tail})"
        label = label or name
        if suffix[0] not in "CS":
            values: list[Any] = [self._plain(v, suffix, full) for v in raw]
            kind: Any = pl.String if suffix == "X" else pl.Datetime if suffix == "T" else pl.Float64
            labels: dict[Any, str] = {0.0: "No", 1.0: "Sí"} if suffix == "B" else {}
            if suffix == "T" and (times := [v for v in values if v is not None]) and all(v.date() == EPOCH.date() for v in times):
                values, kind = [None if v is None else v.strftime("%H:%M:%S") for v in values], pl.String  # solo hora
            self._spread(level, name, label, values, kind, labels, {}, several)
            return
        categories = self.q.categories(node)
        chosen = [_chosen(v, full) for v in raw]
        by_value = _by_value(categories)
        for number in sorted({x for v in chosen if v for x in v} - by_value.keys()):
            if number not in self.q.names:
                raise ValueError(f"{MISMATCH}: {full} tiene la categoría {number}, que no existe en el MDD.")
            c = Category(self.q.names[number], self.q.names[number], number, None, None)
            if same := next((x for x in categories if c.name.lower() in (x.name.lower(), x.full.lower())), None):
                c = same
            else:
                categories.append(c)
            by_value[number] = c
        chosen = [v and [by_value[x].value for x in v] for v in chosen]
        by_value = {c.value: c for c in categories}
        if level.table == "L1" and name.lower() == "datacollection.status":
            self.statuses = {}
            for v in chosen:  # una entrevista completa lleva además otras marcas, como «Signal» o «Revisada»
                states = {by_value[x].name.lower(): by_value[x].label for x in v or []}
                if "test" in states or "completed" not in states:
                    reason = states.get("test") or ", ".join(states.values()) or "Sin estado"
                    self.statuses[reason] = self.statuses.get(reason, 0) + 1
        if suffix == "C1" or self.q.single(node):
            if any(v and len(v) > 1 for v in chosen):
                raise ValueError(f"{full}: es de respuesta única en el MDD y el DDF guarda varias.")
            codes = numbering(categories)
            convert = {c.value: float(codes[c.name]) if codes else c.name for c in categories if c.value is not None}
            of = {c.name: float(codes[c.name]) if codes else c.name for c in categories}
            self._spread(level, name, label, [convert[v[0]] if v else None for v in chosen], pl.Float64 if codes else pl.String,
                         {of[c.name]: c.label for c in categories}, {of[c.name]: s for c in categories if (s := state_of(c))}, several)
            return
        for c in categories:  # múltiple: una columna «No / Sí» por categoría, entre quienes respondieron
            self._spread(level, f"{name}{{{c.name}}}", f"{label}: {c.label}", [None if v is None else float(c.value in v) for v in chosen], pl.Float64, {0.0: "No", 1.0: "Sí"}, {},
                         several, battery=name, choice=c.label)

    @staticmethod
    def _plain(value: Any, suffix: str, name: str) -> Any:
        if suffix == "X":
            return None if value is None else str(value)
        number = _number(value, name)
        if number is None or suffix in "LD":
            return number
        if suffix == "B":
            return float(number != 0)
        try:
            return EPOCH + dt.timedelta(seconds=round(number * 86400))
        except OverflowError as e:
            raise ValueError(f"{name}: el DDF guarda una fecha que no es válida.") from e

    def _spread(self, level: Level, name: str, label: str, values: list[Any], kind: Any, labels: dict[Any, str], states: dict[Any, str], several: bool, battery: str | None = None, choice: str | None = None) -> None:
        """Una columna por iteración: «P4[{espera}].nota». La encuesta sin esa iteración queda vacía."""
        if not level.path:
            self._add(name, label, values, kind, labels, states, battery, choice=choice)
            return
        by_iteration: dict[tuple[str, ...], list[Any]] = {}
        for (case, items), value in zip(level.rows, values):
            by_iteration.setdefault(items, [None] * self.cases)[case] = value
        titles = [self.q.label(x.loop.node) if x.loop else "" for x in level.path]
        group = ".".join([*(x.title for x in level.path), battery or name])
        for combination in product(*(x.iterations for x in level.path)):
            full = ".".join([f"{x.title}[{{{item}}}]" for x, (item, _) in zip(level.path, combination)] + [name])
            text = ": ".join([titles[-1] or (label if not several else level.title), " · ".join(t for _, t in combination)])
            item = " · ".join(t for _, t in combination).strip(" :")
            if several or battery:
                text += f" · {label}"
                item += f" · {label}"
            self._add(full, text, by_iteration.get(tuple(i for i, _ in combination), [None] * self.cases), kind, labels, states, group, item, choice)

    def _add(self, name: str, label: str, values: list[Any], kind: Any, labels: dict[Any, str], states: dict[Any, str], battery: str | None, item: str = "", choice: str | None = None) -> None:
        if name.lower() in self.taken:
            raise ValueError(f"{name}: la variable está repetida en el DDF.")
        self.taken.add(name.lower())
        info, column = describe(name, label, pl.Series(name, values, dtype=kind), labels, states=states, battery=battery)
        if item and choice is None:
            info["item"] = item
        if choice is not None:  # «P6{tarjeta}» es parte de la pregunta múltiple «P6»
            whole = name[:name.rindex("{")]
            info["part"] = True
            title = (item or label).removesuffix(f": {choice}")
            self.sets.setdefault(whole, dict(name=whole, label=title, counted="1", members=[]))["members"].append([name, choice])
        self.variables.append(info)
        if column is not None:
            self.columns.append(column)

    def notes(self) -> list[list[str]]:
        def listing(names: list[str]) -> str:
            return ", ".join(names[:6]) + (f" y {len(names) - 6} más" if len(names) > 6 else "")

        out = [["Correspondencia MDD y DDF", f"Sin definición en el MDD: {listing(self.unknown)}. Se leen con su nombre, sin etiquetas" if self.unknown else "Todas las variables del DDF están en el MDD",
                "warning" if self.unknown else "ok"]]
        if self.unread:
            out.append(["Variables no leídas", f"{listing(self.unread)}: tipo no admitido", "warning"])
        if self.statuses is not None:
            pending = [f"{label}: {n}" for label, n in self.statuses.items()]
            out.append(["Entrevistas incompletas o de prueba", f"{', '.join(pending)}. Entran al cálculo: si no corresponde, exporte el DDF sin ellas" if pending else "Ninguna", "warning" if pending else "ok"])
        return out


def _extract(compressed: Path, folder: Path) -> Path:
    """Un .dzf contiene el .ddf comprimido."""
    try:
        with zipfile.ZipFile(compressed) as z:
            inside = [x for x in z.infolist() if x.filename.lower().endswith(".ddf")]
            if len(inside) != 1:
                raise ValueError("El archivo DZF no contiene un DDF.")
            if inside[0].file_size > MAX_BYTES:
                raise ValueError("El DDF comprimido en el DZF supera 4 GB.")
            with z.open(inside[0]) as source, (folder / "casos.ddf").open("wb") as target:
                shutil.copyfileobj(source, target)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as e:
        raise ValueError("El archivo DZF no se puede descomprimir. Ábralo en Dimensions: junto a él aparece el .ddf, que sí se puede cargar.") from e
    return folder / "casos.ddf"


def read(mdd: Path, cases: Path, folder: Path) -> dict[str, Any]:
    """Convierte el par original (.mdd con su .ddf o .dzf), que no se modifica. Devuelve la estructura."""
    questionnaire = Questionnaire(mdd)
    # La copia descomprimida tiene datos personales: se borra al terminar.
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        ddf = _extract(cases, Path(temporary)) if cases.suffix == ".dzf" else cases
        with ddf.open("rb") as f:
            if f.read(16) != b"SQLite format 3\0":
                raise ValueError("El archivo DDF no es de Dimensions.")
        try:
            db = open_database(ddf)
            try:
                reader = _Reader(questionnaire, db)
                reader.run()
            finally:
                db.close()
        except (sqlite3.Error, struct.error, IndexError) as e:
            raise ValueError(DAMAGED) from e
    return save(folder, reader.cases, reader.variables, reader.columns, notes=reader.notes(), sets=list(reader.sets.values()))
