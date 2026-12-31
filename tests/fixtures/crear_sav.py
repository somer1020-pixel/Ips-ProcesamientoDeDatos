"""Crea dos olas SPSS con casos inventados. Uso: python crear_sav.py carpeta

Cada 100 casos: satisfacción 50 con 7, 10 con 6, 15 con 5, 20 con 3 y 5 con 99; NPS 40 con 10, 30 con 8, 20 con 6 y 10 vacíos.
Resultados esperados, a mano: Top 2 Box 60/95 = 63,2%; NPS 100*(40-20)/90 = 22,2.
La segunda ola repite un ID al final y agrega la zona «Sur».
"""

import datetime as dt
import sys
from pathlib import Path

import polars as pl
import pyreadstat

ENDS = {1.0: "Muy insatisfecho", 7.0: "Muy satisfecho", 99.0: "No sabe / No responde"}
LABELS = dict(FOLIO="Folio de la encuesta", FECHA="Fecha de la entrevista", NOMBRE_CLIENTE="Nombre", FONO="Teléfono", P1="Satisfacción general con el servicio",
              P2="¿Qué tan probable es que recomiende la empresa?", P4_1="Satisfacción con: el tiempo de espera", P4_2="Satisfacción con: la amabilidad del personal",
              P4_3="Satisfacción con: la solución entregada", D1="Sexo", D2="Zona", CANAL="Canal de atención", REGALO="¿Recibió un regalo?", COMENT="Comentarios sobre su experiencia",
              AUTORIZA="¿Autoriza compartir sus respuestas junto con sus datos?")
VALUES = dict(P1=ENDS, P4_1=ENDS, P4_2=ENDS, P4_3=ENDS, D1={1.0: "Hombre", 2.0: "Mujer"}, CANAL={1.0: "Sucursal", 2.0: "Web"}, REGALO={1.0: "Sí", 2.0: "No"}, AUTORIZA={1.0: "Sí, autorizo", 2.0: "No autorizo"})
TEXTS = ["Muy buena atención", "La espera fue muy larga", "Llámenme al +56 9 1234 5678", "", "Rápido y amable", "La espera fue larga"]


def cases(month: int, zones: list[str], repeat: bool) -> dict[str, list]:
    n = 300
    block = [7.0] * 50 + [6.0] * 10 + [5.0] * 15 + [3.0] * 20 + [99.0] * 5
    nps = [10.0] * 40 + [8.0] * 30 + [6.0] * 20 + [None] * 10
    noise = [(i * 7919) % 5 - 2 for i in range(n)]

    def attribute(k: int) -> list[float]:
        return [float(min(7, max(1, (5 if block[i % 100] == 99 else block[i % 100]) + noise[(i * k) % n]))) for i in range(n)]

    data = dict(FOLIO=[month * 1000.0 + i for i in range(n)], FECHA=[dt.date(2026, month, 1 + i % 28) for i in range(n)], NOMBRE_CLIENTE=[f"Persona inventada {i}" for i in range(n)],
                FONO=[912345000.0 + i for i in range(n)], P1=block * 3, P2=nps * 3, P4_1=attribute(1), P4_2=attribute(3), P4_3=attribute(7),
                D1=[1.0 + (i * 13 // 7) % 2 for i in range(n)], D2=[1.0 + (i * 11 // 3) % len(zones) for i in range(n)], CANAL=[1.0 + (i // 3) % 2 for i in range(n)],
                REGALO=[1.0 + (i // 5) % 2 for i in range(n)], COMENT=[TEXTS[(i * 5) % 6] for i in range(n)],
                AUTORIZA=[2.0 if i % 10 == 9 else 1.0 for i in range(n)])
    if repeat:
        data = {k: [*v, v[0]] for k, v in data.items()}
    return data


def wave(path: Path, month: int, zones: list[str], repeat: bool) -> None:
    data = cases(month, zones, repeat)
    pyreadstat.write_sav(pl.DataFrame(data), str(path), column_labels=LABELS, variable_value_labels=VALUES | {"D2": {i + 1.0: z for i, z in enumerate(zones)}})


def accumulated(path: Path) -> None:
    """Agosto, septiembre y octubre en un solo archivo. Cinco entrevistas de la ola de septiembre se hicieron en octubre, una de agosto no dice su ola
    y en agosto no se preguntó P1."""
    parts = [cases(m, ["Norte", "Centro"], repeat=False) for m in (8, 9, 10)]
    data = {k: [x for p in parts for x in p[k]] for k in parts[0]}
    data["OLA"] = [f"Medición {name} 2026" for name in ("AGOSTO", "septiembre", "Octubre") for _ in range(300)]
    data["OLA"][299] = ""
    data["VISITA"] = [d.strftime("%d-%m-%Y") for d in data["FECHA"]]
    data["FECHA"][300:305] = [dt.date(2026, 10, 2)] * 5
    data["P1"][:300] = [None] * 300
    pyreadstat.write_sav(pl.DataFrame(data), str(path), column_labels=LABELS | dict(OLA="Ola de medición", VISITA="Fecha de la visita"),
                         variable_value_labels=VALUES | {"D2": {1.0: "Norte", 2.0: "Centro"}})


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    wave(folder / "ola-2026-10.sav", 10, ["Norte", "Centro"], repeat=False)
    wave(folder / "ola-2026-11.sav", 11, ["Norte", "Centro", "Sur"], repeat=True)
    accumulated(folder / "acumulado.sav")
