"""Crea una ficha comercial y un proceso anterior inventados para los casos de crear_dimensions.py. Uso: python crear_ficha.py carpeta"""

import sys
from pathlib import Path

from openpyxl import Workbook


def form(path: Path) -> None:
    book = Workbook()
    data = book.active
    data.title = "FICHA DE PROCESOS"
    data["B9"], data["B10"] = "CÓDIGO ESTUDIO", 990001234
    banner = book.create_sheet("Banner")
    banner["B3"] = "PROCESO ESTUDIO INVENTADO"
    for c, v in {"C6": "TOTAL", "D6": "VARIABLE EN BASE\nSEXO", "F6": "VARIABLE EN BASE\nZONA", "H6": "VARIABLE EN BASE\nPLANETA", "D7": "HOMBRE", "E7": "MUJER"}.items():
        banner[c] = v
    banner["B12"], banner["C13"], banner["D13"] = "CRUCE 1", "TOTAL", "VARIABLE BASE\nCANAL"
    for r, (code, text) in enumerate([("P1", "Satisfacción"), ("P4_espera_nota", "Espera"), ("P77", "No existe")], 14):
        banner[f"A{r}"], banner[f"B{r}"] = code, text
    banner["B20"], banner["D21"], banner["A22"] = "CRUCE 2", "VARIABLE BASE\nZONA", "P2"
    book.create_sheet("Preguntas abiertas")["B4"] = "La P9 procesar con base total y con base por notas (6 + 7) / (5) / (1 a 4)."
    asked = book.create_sheet("Cuestionario")
    for r, code in enumerate(["P1", "P9", "P4_espera_nota", "P2", "P6"], 3):
        asked[f"A{r}"] = code
    book.save(path)


def previous(path: Path) -> None:
    book = Workbook()
    book.active.title = "Table of Contents"
    sheet = book.create_sheet("Tables")
    for row in (["Home"], ["Estudio anterior"], ["P9. ¿Por qué pone esa nota?"], ["Tabla: 1 de 1"], ["", "Total"], ["", "Total"], ["", "%"], ["Base Total", 10], [""],
                ["010.POSITIVOS.ATENCIÓN", 90], ["Atienden rápido", 50], ["Son amables", 60], ["200.NEGATIVOS.PRECIO", 20], ["Es caro", 20], [""], ["Fecha : 01 / 01 / 2026"]):
        sheet.append(row)
    book.save(path)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    form(folder / "ficha.xlsx")
    previous(folder / "proceso-anterior.xlsx")
