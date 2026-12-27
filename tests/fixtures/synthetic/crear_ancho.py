"""Crea un par MDD + DDF inventado con una tabla de miles de columnas. Uso: python crear_ancho.py carpeta nombre casos columnas

Necesita un SQLite compilado con -DSQLITE_MAX_COLUMN=32767: el que trae Python no puede crear ni abrir estas tablas.
Por eso ancho.mdd y ancho.ddf (30 casos, 2600 preguntas) están guardados junto a este archivo.
La pregunta i del caso c vale (c * 31 + i * 17) % 7 + 1, y queda vacía si (c + i) es múltiplo de 11.
"""

import sqlite3
import sys
from pathlib import Path


def note(case: int, question: int) -> int | None:
    return None if (case + question) % 11 == 0 else (case * 31 + question * 17) % 7 + 1


def main(folder: Path, name: str, cases: int, questions: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    text = lambda t: f'<labels context="LABEL"><text context="QUESTION" xml:lang="es-CL">{t}</text></labels>'  # noqa: E731
    scale = "".join(f'<category name="_{k}">{text(k)}</category>' for k in range(1, 8))
    variables = "".join(f'<variable id="v{i}" name="Q{i}" type="3" min="1" max="1">{text(f"Pregunta {i}")}<categories><categories categoriesref="#s"/></categories></variable>' for i in range(questions))
    fields = "".join(f'<variable name="Q{i}" ref="v{i}"/>' for i in range(questions))
    ids = "".join(f'<categoryid name="_{k}" value="{500 + k}"/>' for k in range(1, 8))
    (folder / f"{name}.mdd").write_text(
        f'<xml><mdm:metadata xmlns:mdm="m"><definition><categories id="s" name="Escala">{scale}</categories><variable id="c" name="COMENTARIO" type="2">{text("Comentario")}</variable>{variables}</definition>'
        f'<design><fields name="@fields">{fields}<variable name="COMENTARIO" ref="c"/></fields></design><languages base="es-CL"/><categorymap>{ids}</categorymap></mdm:metadata></xml>', "utf-8")
    path = folder / f"{name}.ddf"
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE [Levels] ([TableName] TEXT, [ParentName] TEXT, [DSCTableName] TEXT)")
    db.execute("INSERT INTO [Levels] VALUES ('L1', '', 'HDATA')")
    db.execute(f"CREATE TABLE [L1] ([:P0] INTEGER PRIMARY KEY, [LevelId:L] INTEGER, [Respondent.Serial:L] INTEGER, {', '.join(f'[Q{i}:C1] INTEGER' for i in range(questions))}, [COMENTARIO:X] TEXT)")
    rows = ((c + 1, c + 1, c + 1, *(None if (n := note(c, i)) is None else 500 + n for i in range(questions)), f"Comentario ñandú {c} " * (c % 5 * 40)) for c in range(cases))
    db.executemany(f"INSERT INTO [L1] VALUES ({', '.join('?' * (questions + 4))})", rows)
    db.commit()
    db.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
