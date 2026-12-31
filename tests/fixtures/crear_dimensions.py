"""Crea en formato Dimensions (.mdd + .ddf) los mismos casos inventados de crear_sav.py. Uso: python crear_dimensions.py carpeta

El .mdd y el .ddf imitan la estructura que documenta UNICOM; no los generó Dimensions.
P4 es una grilla, P6 es múltiple, D1 no tiene números y el número interno de cada categoría cambia de una ola a otra.
"""

import datetime as dt
import sqlite3
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from crear_sav import ENDS, LABELS, cases

SCALE = [(f"_{i}", ENDS.get(float(i), str(i))) for i in range(1, 8)] + [("NS", "No sabe / No responde")]
ITEMS = [("espera", "el tiempo de espera"), ("amabilidad", "la amabilidad del personal"), ("solucion", "la solución entregada")]
REASONS = [("rapidez", "Atienden rápido"), ("amables", "Son amables"), ("caro", "Es caro"), ("nadie", "Código que nadie usa")]
SERVICES = [("cuenta", "Cuenta corriente"), ("tarjeta", "Tarjeta"), ("credito", "Crédito")]


def reasons(i: int) -> list[str]:
    """Codificación inventada de la abierta P9: uno de cada cuatro no responde."""
    return [["rapidez"], ["rapidez", "amables"], ["caro"], []][i % 4]


def _labels(text: str) -> str:
    return f'<labels context="LABEL"><text context="QUESTION" xml:lang="en-US">(english)</text><text context="QUESTION" xml:lang="es-CL">{escape(text)}</text></labels>'


def _category(name: str, text: str) -> str:
    return f"<category id={quoteattr('c' + name)} name={quoteattr(name)}>{_labels(text)}</category>"


def write(folder: Path, name: str, month: int, zones: list[str], repeat: bool) -> None:
    data = cases(month, zones, repeat)
    n = len(data["FOLIO"])
    ids: dict[str, int] = {}

    def number(category: str) -> int:
        return ids.setdefault(category.lower(), len(ids) + 10 * month)

    definition, design, block = [], [], []

    def variable(id_: str, var: str, kind: int, label: str, categories: str = "", top: str = "", where: list[str] | None = None) -> None:
        definition.append(f'<variable id="{id_}" name="{var}" type="{kind}"{top}>{_labels(label)}{categories}</variable>')
        if where is not None:
            where.append(f'<variable id="d{id_}" name="{var}" ref="{id_}"/>')

    def listed(options: list[tuple[str, str]]) -> str:
        return f'<categories global-name-space="-1">{"".join(_category(*o) for o in options)}</categories>'

    one = ' min="1" max="1"'
    definition.append(f'<categories id="escala" name="Escala7" global-name-space="0">{"".join(_category(*o) for o in SCALE)}</categories>')
    shared = '<categories global-name-space="-1"><deleted/><categories id="uso" name="Escala7" categoriesref="escala" global-name-space="-1" inline="-1" ref_name="Escala7"><deleted/></categories></categories>'
    variable("_1", "Serial", 1, "Número de serie")
    variable("_2", "StartTime", 5, "Inicio de la entrevista")
    variable("_3", "Status", 3, "Estado de la entrevista", listed([("Completed", "Completed"), ("Signal", "Signal"), ("Active", "Active"), ("Test", "Test")]))
    variable("_10", "FOLIO", 1, LABELS["FOLIO"], where=design)
    variable("_11", "NOMBRE_CLIENTE", 2, LABELS["NOMBRE_CLIENTE"], where=design)
    variable("_12", "FONO", 6, LABELS["FONO"], where=design)
    variable("_13", "P1", 3, "<b>Satisfacción general</b> con el servicio", shared, one, design)
    # El nombre va de _1 a _11 y la nota está en la etiqueta: vale la etiqueta.
    nps = [(f"_{i + 1}", f"{i}" + {0: " Nada probable", 10: " Muy probable"}.get(i, "")) for i in range(11)]
    variable("_14", "P2", 3, LABELS["P2"], listed(nps), one, design)
    variable("_15", "nota", 3, "Nota", shared, one)
    design.append(f'<grid id="g4" name="P4" type="1">{_labels("Satisfacción con")}{listed(ITEMS)}<class name="@class"><fields><variable id="d_15" name="nota" ref="_15"/></fields></class></grid>')
    variable("_16", "P6", 3, "Productos que tiene", listed(SERVICES), "", design)
    variable("_17", "D1", 3, LABELS["D1"], listed([("Hombre", "Hombre"), ("Mujer", "Mujer")]), one, block)
    variable("_18", "D2", 3, LABELS["D2"], listed([(f"_{i + 1}", z) for i, z in enumerate(zones)]), one, block)
    design.append(f'<class id="b1" name="Clasificacion"><fields>{"".join(block)}</fields></class>')
    variable("_19", "CANAL", 3, LABELS["CANAL"], listed([("_1", "Sucursal"), ("_2", "Web")]), one, design)
    variable("_20", "REGALO", 7, LABELS["REGALO"], where=design)
    variable("_21", "COMENT", 2, LABELS["COMENT"], where=design)
    variable("_22", "P9", 2, "P9. ¿Por qué pone esa nota?", where=design)
    variable("_23", "P9_COD", 3, "P9. ¿Por qué pone esa nota?", listed(REASONS), "", design)
    for i in range(1, 9):  # preguntas programadas que nadie respondió
        variable(f"_3{i}", f"RESERVA{i}", 2, f"Pregunta de reserva {i}", where=design)

    def score(v: float) -> int:
        return number("NS" if v == 99 else f"_{v:.0f}")

    start = [(dt.datetime(d.year, d.month, d.day, 10, 30) - dt.datetime(1899, 12, 30)).total_seconds() / 86400 for d in data["FECHA"]]
    top = {
        "Respondent.Serial:L": list(range(1, n + 1)), "DataCollection.StartTime:T": start, "DataCollection.Status:S": [f";{number('Completed')};{number('Signal')};"] * n,
        "FOLIO:L": [int(x) for x in data["FOLIO"]], "NOMBRE_CLIENTE:X": data["NOMBRE_CLIENTE"], "FONO:D": data["FONO"],
        "P1:C1": [score(x) for x in data["P1"]], "P2:C1": [None if x is None else number(f"_{x + 1:.0f}") for x in data["P2"]],
        "P6:S": [";" + "".join(f"{number(s)};" for j, (s, _) in enumerate(SERVICES) if (i >> j) & 1 or not i & 7 and j == 0) for i in range(n)],
        "Clasificacion.D1:C1": [number(["Hombre", "Mujer"][int(x) - 1]) for x in data["D1"]], "Clasificacion.D2:C1": [number(f"_{x:.0f}") for x in data["D2"]],
        "CANAL:C1": [number(f"_{x:.0f}") for x in data["CANAL"]], "REGALO:B": [-1 if x == 1 else 0 for x in data["REGALO"]], "COMENT:X": data["COMENT"],
        "P9:X": [None if not reasons(i) else f"Motivo inventado {i}" for i in range(n)],
        "P9_COD:S": [";" + "".join(f"{number(c)};" for c in reasons(i)) if reasons(i) else None for i in range(n)],
        **{f"RESERVA{i}:X": [None] * n for i in range(1, 9)},
    }
    rows = [(i + 1, number(item), score(data[f"P4_{j + 1}"][i])) for i in range(n) for j, (item, _) in enumerate(ITEMS)]
    for c in [x for x, _ in nps]:
        number(c)
    number("Test")
    number("Active")
    for c, _ in SCALE:  # Dimensions numera también cada opción dentro de su lista
        number(f"Escala7.{c}")

    folder.mkdir(parents=True, exist_ok=True)
    system = ('<system><class name="Respondent"><fields><variable name="Serial" ref="_1"/></fields></class><class name="DataCollection"><fields>'
              '<variable name="StartTime" ref="_2"/><variable name="Status" ref="_3"/></fields></class></system>')
    known = "".join(f'<categoryid name="{k}" value="{v}"/>' for k, v in ids.items())
    (folder / f"{name}.mdd").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<?xml-stylesheet type="text/xsl" href="mdd.xslt"?>\n<xml><mdm:metadata xmlns:mdm="http://www.spss.com/mr/dm/metadatamodel/Arc 3/2000-02-04">'
        f'<definition>{"".join(definition)}</definition>{system}<design><fields name="@fields">{"".join(design)}</fields></design>'
        f'<languages base="es-CL"><language name="es-CL"/><language name="en-US"/></languages><categorymap>{known}</categorymap></mdm:metadata></xml>', "utf-8")
    path = folder / f"{name}.ddf"
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE "Levels" (TableName TEXT, ParentName TEXT, DSCTableName TEXT)')
    db.executemany('INSERT INTO "Levels" VALUES (?, ?, ?)', [("L1", "", "HDATA"), ("L2", "L1", "P4")])
    db.execute(f'CREATE TABLE "L1" ([:P0] INTEGER PRIMARY KEY, [LevelId:L] INTEGER, {", ".join(f"[{c}]" for c in top)})')
    db.executemany(f'INSERT INTO "L1" VALUES ({", ".join("?" * (len(top) + 2))})', [(i + 1, i + 1, *(v[i] for v in top.values())) for i in range(n)])
    db.execute('CREATE TABLE "L2" ([:P1] INTEGER, [:P0] INTEGER PRIMARY KEY, [LevelId:L] INTEGER, [nota:C1] INTEGER)')
    db.executemany('INSERT INTO "L2" VALUES (?, ?, ?, ?)', [(p, k + 1, item, v) for k, (p, item, v) in enumerate(rows)])
    db.commit()
    db.close()


if __name__ == "__main__":
    target = Path(sys.argv[1])
    write(target, "ola-2026-10", 10, ["Norte", "Centro"], repeat=False)
    write(target, "ola-2026-11", 11, ["Norte", "Centro", "Sur"], repeat=True)
