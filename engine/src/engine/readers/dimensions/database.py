"""Lee las tablas de un .ddf, que es una base SQLite.

La biblioteca SQLite de Python se compila con un tope de 2000 columnas por tabla y Dimensions no lo tiene. Cuando un
archivo lo supera se usa `WideFile`, que recorre directamente el formato de archivo (https://www.sqlite.org/fileformat2.html).
Ninguna de las dos escribe.
"""

import re
import sqlite3
import struct
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

DAMAGED = "El archivo DDF está dañado o incompleto. Ciérrelo en Dimensions y expórtelo otra vez."


class Database(Protocol):
    def tables(self) -> set[str]: ...
    def columns(self, table: str) -> list[str]: ...
    def rows(self, table: str, columns: list[str], order: Sequence[str] = ()) -> list[tuple]: ...
    def close(self) -> None: ...


class SqliteFile:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        self.db.text_factory = lambda b: b.decode("utf-8", "replace")

    @staticmethod
    def _quote(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def tables(self) -> set[str]:
        return {name for (name,) in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def columns(self, table: str) -> list[str]:
        return [r[1] for r in self.db.execute(f"PRAGMA table_info({self._quote(table)})")]

    def rows(self, table: str, columns: list[str], order: Sequence[str] = ()) -> list[tuple]:
        by = f" ORDER BY {', '.join(map(self._quote, order))}" if order else ""
        return self.db.execute(f"SELECT {', '.join(map(self._quote, columns))} FROM {self._quote(table)}{by}").fetchall()

    def close(self) -> None:
        self.db.close()


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = 0
    for i in range(8):
        byte = data[at + i]
        value = value << 7 | byte & 127
        if byte < 128:
            return value, at + i + 1
    value = value << 8 | data[at + 8]
    return value - (1 << 64) if value >> 63 else value, at + 9


SIZES = (0, 1, 2, 3, 4, 6, 8, 8, 0, 0)
_REAL = struct.Struct(">d")
_WORD = re.compile(r"""\s+|--[^\n]*|/\*.*?\*/|(?P<quoted>\[[^\]]*\]|"(?:[^"]|"")*"|`(?:[^`]|``)*`)|(?P<text>'(?:[^']|'')*')|(?P<bare>[^\s(),'"`\[]+)|(?P<sign>[(),])""", re.DOTALL)


def _definition(sql: str) -> tuple[list[str], int | None]:
    """Columnas de un CREATE TABLE y cuál es la clave entera, que SQLite no guarda en la fila."""
    parts: list[list[tuple[str, str]]] = [[]]
    depth = 0
    for m in _WORD.finditer(sql):
        kind = m.lastgroup
        if kind is None:
            continue
        word = m[0]
        if word == "(":
            depth += 1
            if depth == 1:
                continue
        elif word == ")":
            depth -= 1
            if depth == 0:
                if "WITHOUT" in sql[m.end():].upper().split():
                    raise ValueError("El archivo DDF usa una estructura de tabla que esta versión no puede leer.")
                break
        if depth == 1 and word == ",":
            parts.append([])
        elif depth:
            parts[-1].append((kind, word))
    names: list[str] = []
    types: list[str] = []
    key: int | None = None
    for part in parts:
        if not part:
            continue
        kind, word = part[0]
        words = [w.upper() for k, w in part if k in ("bare", "sign")]
        if kind == "bare" and word.upper() in ("CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN"):
            upper = [w.upper() if k == "bare" else "" for k, w in part]
            at = upper.index("PRIMARY") + 3 if "PRIMARY" in upper else len(part)  # PRIMARY KEY ( columna )
            inside = [_name(w) for k, w in part[at:] if k != "sign"][:1] if "," not in [w for _, w in part[at:]] else []
            if inside and inside[0] in names and types[names.index(inside[0])] == "INTEGER":
                key = names.index(inside[0])
            continue
        names.append(_name(word))
        types.append(words[0] if kind == "quoted" and words else words[1] if len(words) > 1 else "")
        text = " ".join(words)
        if types[-1] == "INTEGER" and re.search(r"\bPRIMARY KEY\b(?! DESC)", text):
            key = len(names) - 1
    return names, key


def _name(word: str) -> str:
    if word[0] == "[":
        return word[1:-1]
    return word[1:-1].replace(word[0] * 2, word[0]) if word[0] in "\"`'" else word


class WideFile:
    """Solo tablas comunes. Lee los bytes de cada fila una vez y descifra las columnas por bloques, en orden."""

    def __init__(self, path: Path):
        self.data = path.read_bytes()
        size, = struct.unpack(">H", self.data[16:18])
        self.size = 65536 if size == 1 else size
        self.usable = self.size - self.data[20]
        self.encoding = {1: "utf-8", 2: "utf-16-le", 3: "utf-16-be"}.get(struct.unpack(">I", self.data[56:60])[0], "utf-8")
        self.schema: dict[str, tuple[int, list[str], int | None]] = {}
        self.loaded: tuple[str, list[tuple[int, bytes]]] = ("", [])
        self.cursor: tuple[int, list[tuple[int, int]]] = (0, [])
        for kind, name, _, page, sql in (self._record(payload, 5) for _, payload in self._table(1)):
            if kind == "table" and sql:
                self.schema[name] = (page, *_definition(sql))

    def tables(self) -> set[str]:
        return set(self.schema)

    def columns(self, table: str) -> list[str]:
        return self.schema[table][1]

    def close(self) -> None:
        self.data, self.loaded = b"", ("", [])

    def _page(self, number: int) -> bytes:
        page = self.data[(number - 1) * self.size:number * self.size]
        if number < 1 or len(page) < self.size:
            raise ValueError(DAMAGED)
        return page

    def _table(self, root: int) -> Iterator[tuple[int, bytes]]:
        """Filas en orden de clave. Las páginas forman un árbol; una repetida es un archivo dañado."""
        pending, seen = [root], set()
        while pending:
            number = pending.pop()
            if number in seen:
                raise ValueError(DAMAGED)
            seen.add(number)
            page = self._page(number)
            at = 100 if number == 1 else 0
            kind, cells = page[at], struct.unpack(">H", page[at + 3:at + 5])[0]
            first = at + (12 if kind == 5 else 8)
            pointers = struct.unpack(f">{cells}H", page[first:first + 2 * cells])
            if kind == 5:
                children = [struct.unpack(">I", page[p:p + 4])[0] for p in pointers]
                pending.extend(reversed([*children, struct.unpack(">I", page[at + 8:at + 12])[0]]))
            elif kind == 13:
                for p in pointers:
                    length, p = _varint(page, p)
                    row, p = _varint(page, p)
                    yield row, self._payload(page, p, length)
            else:
                raise ValueError(DAMAGED)

    def _payload(self, page: bytes, at: int, length: int) -> bytes:
        most = self.usable - 35
        if length <= most:
            return page[at:at + length]
        least = (self.usable - 12) * 32 // 255 - 23
        local = least + (length - least) % (self.usable - 4)
        local = local if local <= most else least
        out = [page[at:at + local]]
        following, = struct.unpack(">I", page[at + local:at + local + 4])
        missing = length - local
        while missing > 0:  # cada página resta, así que termina aunque el archivo esté dañado
            extra = self._page(following)
            following, = struct.unpack(">I", extra[:4])
            out.append(extra[4:4 + min(missing, self.usable - 4)])
            missing -= self.usable - 4
        return b"".join(out)

    def _value(self, payload: bytes, kind: int, at: int) -> Any:
        if kind == 0:
            return None
        if kind >= 12:
            raw = payload[at:at + (kind - 12) // 2]
            return raw.decode(self.encoding, "replace") if kind & 1 else raw
        if kind == 7:
            return _REAL.unpack_from(payload, at)[0]
        if kind >= 8:
            if kind > 9:
                raise ValueError(DAMAGED)
            return kind - 8
        return int.from_bytes(payload[at:at + SIZES[kind]], "big", signed=True)

    def _record(self, payload: bytes, count: int) -> list[Any]:
        end, head = _varint(payload, 0)
        body, out = end, []
        while head < end and len(out) < count:
            kind, head = _varint(payload, head)
            out.append(self._value(payload, kind, body))
            body += SIZES[kind] if kind < 10 else (kind - 12) // 2
        return out + [None] * (count - len(out))

    def rows(self, table: str, columns: list[str], order: Sequence[str] = ()) -> list[tuple]:
        page, names, key = self.schema[table]
        lower = {n.lower(): i for i, n in enumerate(names)}
        wanted = [lower[c.lower()] for c in columns]
        if order and (key is None or [key] != [lower[c.lower()] for c in order]):
            self.loaded = ("", [])
            by = self.rows(table, list(order))
            found = self.rows(table, columns)
            return [found[i] for i in sorted(range(len(found)), key=lambda i: [(v is not None, v) for v in by[i]])]
        if self.loaded[0] != table:
            self.loaded = table, list(self._table(page))
            self.cursor = 0, []
        out = self._cells(sorted(set(wanted)), key)
        return list(zip(*(out[i] for i in wanted))) if wanted else []

    def _cells(self, wanted: list[int], key: int | None) -> dict[int, list[Any]]:
        """Sigue desde la última columna leída cuando el pedido avanza: una tabla ancha se recorre una sola vez."""
        rows = self.loaded[1]
        start, places = self.cursor
        if not places or wanted[0] < start:
            start, places = 0, [(_varint(p, 0)[1], _varint(p, 0)[0]) for _, p in rows]
        stop, chosen = wanted[-1] + 1, set(wanted)
        out: dict[int, list[Any]] = {i: [None] * len(rows) for i in wanted}
        moved = []
        for r, ((row, payload), (head, body)) in enumerate(zip(rows, places)):
            end = _varint(payload, 0)[0]
            for i in range(start, stop):
                if head >= end:  # fila anterior a que se agregara la columna
                    break
                kind = payload[head]
                if kind < 128:
                    head += 1
                else:
                    kind, head = _varint(payload, head)
                if kind and i in chosen:
                    out[i][r] = self._value(payload, kind, body)
                body += SIZES[kind] if kind < 10 else (kind - 12) // 2
            if body > len(payload):
                raise ValueError(DAMAGED)
            if key in chosen:
                out[key][r] = row
            moved.append((head, body))
        self.cursor = stop, moved
        return out


def open_database(path: Path) -> Database:
    database = SqliteFile(path)
    try:
        database.tables()
        return database
    except sqlite3.Error as e:
        database.close()
        if "too many columns" not in str(e):
            raise
    try:
        return WideFile(path)
    except (IndexError, struct.error) as e:
        raise ValueError(DAMAGED) from e
