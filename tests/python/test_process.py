"""Procesos con la forma de la ficha comercial. Casos inventados; las cifras se recalculan aquí con la biblioteca estándar."""

import base64
import io
import statistics
import sys
from pathlib import Path

import openpyxl
import pyreadstat
import pytest

sys.path[:0] = [str(Path(__file__).parents[1] / "fixtures"), str(Path(__file__).parent)]
import crear_ficha  # noqa: E402
from crear_dimensions import reasons  # noqa: E402
from test_dimensions import A, B, STUDY, api, approved, change, crear_sav, load, pl  # noqa: E402, F401

DATA = crear_sav.cases(10, ["Norte", "Centro"], False)
P1 = [None if x == 99 else int(x) for x in DATA["P1"]]


def study(api, read: dict, waves=(("202610", A),)) -> str:  # noqa: F811
    r = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave=w, file=f) for w, f in waves], variables=approved(read), changes=[]))
    assert r.status_code == 200, r.text
    return r.json()["key"]


@pytest.fixture
def key(api, tmp_path):  # noqa: F811
    return study(api, load(api, tmp_path, "uno").json())


def content(tmp_path, write) -> dict:
    write(tmp_path / "x.xlsx")
    return dict(content=base64.b64encode((tmp_path / "x.xlsx").read_bytes()).decode())


def run(api, key: str, processes: list[dict], path="/process", **more):  # noqa: F811
    return api.post(path, json=dict(study=key, waves=["202610"], wave="202610", processes=processes) | more)


def rows(table: dict) -> dict:
    return {r["label"]: r["values"] for r in table["rows"]}


def test_notas_por_banner(api, key):  # noqa: F811
    table = run(api, key, [dict(name="Total", tables=[dict(question="P1")], banners=[dict(id="Clasificacion.D1", base=True), dict(id="CANAL")])]).json()["tables"][0]
    assert [(c["group"], c["label"], c["n"]) for c in table["columns"]][:2] == [("Total", "Total", 285), ("Sexo", "Base", 285)]
    assert [c["label"] for c in table["columns"]][2:] == ["Hombre", "Mujer", "Sucursal", "Web"]
    r = rows(table)
    assert list(r) == ["3", "5", "6", "7", "Sat Neta (6+7) - (1a4)", "Notas 6 a 7", "Notas 5", "Notas 1 a 4", "Media", "Desviación típica"]  # nadie puso 1, 2 ni 4
    men = [p for p, s in zip(P1, DATA["D1"], strict=True) if p and s == 1]
    for column, values in ((0, [p for p in P1 if p]), (2, men)):
        top, low = sum(p >= 6 for p in values), sum(p <= 4 for p in values)
        expected = [100 * (top - low) / len(values), 100 * top / len(values), statistics.mean(values), statistics.stdev(values)]
        assert [r[x][column] for x in ("Sat Neta (6+7) - (1a4)", "Notas 6 a 7", "Media", "Desviación típica")] == pytest.approx(expected)


def test_codificada_con_temas_y_filtro_por_notas(api, key):  # noqa: F811
    themes = {"P9_COD": {"Atienden rápido": "010.BIEN", "Son amables": "010.BIEN", "Es caro": "200.MAL"}}
    tables = [dict(question="P9_COD", name="TOTAL"), dict(question="P9_COD", name="Notas de 1 a 4", filter="P1", low=1, high=4)]
    whole, low = run(api, key, [dict(name="Total", tables=tables)], themes=themes).json()["tables"]
    r = rows(whole)
    assert whole["title"] == "P9. ¿Por qué pone esa nota?" and whole["base_label"] == "Base Total" and whole["columns"][0]["n"] == 225
    assert list(r) == ["010.BIEN", "Atienden rápido", "Son amables", "200.MAL", "Es caro"]  # el código que nadie usa no aparece
    assert [round(v[0], 4) for v in r.values()] == [66.6667, 66.6667, 33.3333, 33.3333, 33.3333]  # quien dijo dos cosas buenas cuenta una vez
    inside = [reasons(i) for i, p in enumerate(P1) if p and p <= 4 and reasons(i)]
    assert low["columns"][0]["n"] == len(inside) and rows(low)["200.MAL"][0] == pytest.approx(100 * sum("caro" in x for x in inside) / len(inside))


def test_una_tabla_sin_casos_no_va_al_excel(api, key):  # noqa: F811
    tables = [dict(question="P2", filter="P1", low=1, high=1), dict(question="P2")]
    assert [t["empty"] for t in run(api, key, [dict(name="Total", tables=tables)]).json()["tables"]] == [True, False]
    book = openpyxl.load_workbook(io.BytesIO(run(api, key, [dict(name="Total", tables=tables)], "/process/excel").content))
    assert [r[0].value for r in book["Tables"].iter_rows() if str(r[0].value).startswith("Tabla")] == ["Tabla: 1 de 1"]
    r = run(api, key, [dict(name="Total", tables=tables[:1])], "/process/excel")
    assert r.status_code == 422 and "Ninguna tabla" in r.text


def test_la_ficha_propone_los_procesos(api, key, tmp_path):  # noqa: F811
    form = api.post(f"/studies/{key}/process-form", json=content(tmp_path, crear_ficha.form)).json()
    assert form["code"] == "990001234"
    total, one, two = form["processes"]
    assert (total["file"], one["file"], two["file"]) == ("Proceso total", "Proceso cruces", "Proceso cruces")
    assert total["banners"] == [dict(id="Clasificacion.D1", base=False), dict(id="Clasificacion.D2", base=True)]
    assert [(t["question"], t.get("name", "")) for t in total["tables"]] == [
        ("P1", ""), ("P9_COD", "TOTAL"), ("P9_COD", "Notas de 1 a 4"), ("P9_COD", "Notas 5"), ("P9_COD", "Notas de 6 a 7"), ("P4[{espera}].nota", ""), ("P2", ""), ("P6", ""),
        ("Clasificacion.D1", ""), ("Clasificacion.D2", ""), ("CANAL", "")]
    assert one["banners"] == [dict(id="CANAL", base=True)] and [t["question"] for t in one["tables"]] == ["P1", "P4[{espera}].nota"]
    assert [t["question"] for t in two["tables"]] == ["P2"]
    assert any("PLANETA" in p for p in form["pending"]) and any("P77" in p for p in form["pending"]) and len(form["pending"]) == 2
    # Lo propuesto se puede calcular tal cual.
    assert not any(t["empty"] for t in run(api, key, form["processes"]).json()["tables"])


def test_un_archivo_que_no_es_ficha_se_rechaza(api, key, tmp_path):  # noqa: F811
    for path in ("process-form", "process-themes"):
        r = api.post(f"/studies/{key}/{path}", json=dict(content=base64.b64encode(b"no es un excel").decode()))
        assert r.status_code == 422 and "Excel" in r.text
    assert "No se reconoce la ficha" in api.post(f"/studies/{key}/process-form", json=content(tmp_path, crear_ficha.previous)).text
    assert "No se encontraron temas" in api.post(f"/studies/{key}/process-themes", json=content(tmp_path, crear_ficha.form)).text


def test_los_temas_se_leen_de_un_proceso_anterior_o_del_nuestro(api, key, tmp_path):  # noqa: F811
    expected = {"P9_COD": {"Atienden rápido": "010.POSITIVOS.ATENCIÓN", "Son amables": "010.POSITIVOS.ATENCIÓN", "Es caro": "200.NEGATIVOS.PRECIO"}}
    assert api.post(f"/studies/{key}/process-themes", json=content(tmp_path, crear_ficha.previous)).json()["themes"] == expected
    own = run(api, key, [dict(name="Total", tables=[dict(question="P9_COD")])], "/process/excel", themes=expected).content
    assert api.post(f"/studies/{key}/process-themes", json=dict(content=base64.b64encode(own).decode())).json()["themes"] == expected


def test_excel_con_indice_y_enlaces(api, key):  # noqa: F811
    ask = [dict(name=f"Cruce {i}", tables=[dict(question=q)], banners=[dict(id="CANAL", base=True)]) for i, q in enumerate(["P1", "P2"], 1)]
    book = openpyxl.load_workbook(io.BytesIO(run(api, key, ask, "/process/excel", title="=Estudio", code="99", analyst="Persona", date="01 / 11 / 2026").content))
    index, sheet = book["Table of Contents"], book["Tables"]
    assert index["A1"].value == "=Estudio / Mes Medición: MEDICION OCTUBRE 2026 / Código Estudio: 99" and index["A1"].data_type == "s"
    assert index["B5"].value.startswith("CRUCE_1 P1 | ") and index["B6"].value.startswith("CRUCE_2 P2 | ")
    row = int(index["A6"].hyperlink.location.split("!A")[1]) if index["A6"].hyperlink.location else int(index["A6"].hyperlink.target.split("!A")[1])
    assert sheet.cell(row, 1).value == "Home" and sheet.cell(row + 2, 1).value == index["B6"].value
    values = {r[0].value: r[1] for r in sheet.iter_rows(max_row=row)}
    assert values["Base"].value == 285 and round(values["Notas 6 a 7"].value) == 63 and values["Notas 6 a 7"].number_format == '0"%"' and values["Media"].number_format == "0.0"
    assert "Analista Responsable : Persona" in values


def test_abiertas_codificadas_sin_datos_de_contacto(api, tmp_path):  # noqa: F811
    change(tmp_path / "uno.ddf", "UPDATE L1 SET [P9:X] = 'Llámenme al +56 9 1234 5678' WHERE [:P0] = 1")
    key = study(api, load(api, tmp_path, "uno").json())
    book = openpyxl.load_workbook(io.BytesIO(run(api, key, [dict(name="T", tables=[dict(question="P9_COD")])], "/process/coded", themes={"P9_COD": {"Es caro": "200.MAL"}}).content))
    sheet = [[c.value for c in r] for r in book["P9"]]
    assert sheet[0] == ["Encuesta", "Ola", "P1", "Respuesta", "Código 1", "Código 2", "Tema 1", "Tema 2"] and len(sheet) == 226
    assert "1234" not in str(sheet[1][3]) and sheet[3][4:] == ["Es caro", None, "200.MAL", None]


def test_grilla_numerada_dentro_de_cada_entrevista(api, tmp_path):  # noqa: F811
    """Así las escribe Dimensions: LevelId:C1 en lugar de LevelId:L, y :P0 vuelve a empezar en cada entrevista."""
    change(tmp_path / "uno.ddf", "CREATE TABLE G ([:P1] INTEGER, [:P0] INTEGER, [LevelId:C1] INTEGER, [nota:C1] INTEGER, PRIMARY KEY ([:P1], [:P0]))",
           'INSERT INTO G SELECT [:P1], ROW_NUMBER() OVER (PARTITION BY [:P1] ORDER BY [:P0]), [LevelId:L], [nota:C1] FROM L2', "DROP TABLE L2", "ALTER TABLE G RENAME TO L2")
    r = load(api, tmp_path, "uno")
    assert r.status_code == 200, r.text
    df = pl.read_parquet(tmp_path / "datos/studies" / STUDY / "files" / A / "responses.parquet")
    assert [df[f"P4[{{{x}}}].nota"].to_list() for x in ("espera", "amabilidad", "solucion")] == [DATA[f"P4_{i}"] for i in (1, 2, 3)]


def test_los_conjuntos_multiples_de_spss_son_una_pregunta(api, tmp_path, key, monkeypatch):  # noqa: F811
    """Con categorías (una variable por mención) y dicotómicos, igual que la múltiple de Dimensions."""
    codes = {"rapidez": 1.0, "amables": 2.0, "caro": 3.0}
    data = dict(P1=DATA["P1"], CANAL=DATA["CANAL"], P9=[f"Motivo {i}" for i in range(300)])
    for j in (0, 1):
        data[f"P9_COD{j + 1}"] = [codes[reasons(i)[j]] if len(reasons(i)) > j else None for i in range(300)]
    for j, name in enumerate(codes):
        data[f"R_{j + 1}"] = [float(name in reasons(i)) if reasons(i) else None for i in range(300)]
    labels = {1.0: "Atienden rápido", 2.0: "Son amables", 3.0: "Es caro"}
    folder = tmp_path / "datos/studies" / STUDY / "files" / B
    folder.mkdir(parents=True)
    sets = {"P9_COD": dict(type="C", is_dichotomy=False, counted_value=None, label="P9. ¿Por qué pone esa nota?", variable_list=["P9_COD1", "P9_COD2"]),
            "R": dict(type="D", is_dichotomy=True, counted_value=1, label="Razones", variable_list=["R_1", "R_2", "R_3"])}
    pyreadstat.write_sav(pl.DataFrame(data), str(folder / "original.sav"), column_labels=crear_sav.LABELS | {f"R_{j}": labels[float(j)] for j in (1, 2, 3)},
                         variable_value_labels={"P1": crear_sav.VALUES["P1"], "CANAL": crear_sav.VALUES["CANAL"], "P9_COD1": labels, "P9_COD2": labels})
    original = pyreadstat.read_sav

    def with_sets(*args, **kwargs):  # pyreadstat lee los conjuntos múltiples, pero no los escribe
        df, meta = original(*args, **kwargs)
        meta.mr_sets = sets
        return df, meta

    monkeypatch.setattr(pyreadstat, "read_sav", with_sets)
    read = api.post(f"/real/{STUDY}/files/{B}").json()
    spss = study(api, read, (("202610", B),))
    questions = {q["id"]: q for q in api.get(f"/studies/{spss}/process-catalog").json()["questions"]}
    assert questions["P9_COD"]["kind"] == questions["R"]["kind"] == "multi" and "P9_COD1" not in questions and "R_1" not in questions
    ours = [run(api, spss, [dict(name="T", tables=[dict(question=q)], banners=[dict(id="CANAL")])]).json()["tables"][0] for q in ("P9_COD", "R")]
    other = run(api, key, [dict(name="T", tables=[dict(question="P9_COD")], banners=[dict(id="CANAL")])]).json()["tables"][0]
    assert rows(ours[0]) == rows(ours[1]) == rows(other)


def test_un_trimestre_es_una_sola_base_y_el_peso_se_ve(api, tmp_path):  # noqa: F811
    load(api, tmp_path, "uno", A)
    read = load(api, tmp_path, "dos", B).json()
    r = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202610", file=A), dict(wave="202611", file=B, keep_first=True)], variables=approved(read), changes=[]))
    assert r.status_code == 200, r.text
    # El identificador es el número de serie: la fila con el folio repetido es otra entrevista, 285 + 286.
    ask = [dict(name="T", tables=[dict(question="P1")], banners=[dict(id="Clasificacion.D1", base=True)])]
    more = dict(waves=["202610", "202611"], wave="202611", period="q")
    table = run(api, r.json()["key"], ask, **more).json()["tables"][0]
    assert table["columns"][0]["n"] == 571 and table["columns"][0]["weighted"] is None
    table = run(api, r.json()["key"], ask, **more, weights={"2026T4": dict(method="rim", targets={"Sexo": {"Hombre": 80, "Mujer": 20}})})
    assert table.status_code == 200, table.text
    total, _, men, _ = table.json()["tables"][0]["columns"]
    assert total["n"] == 571 and total["weighted"] is not None and men["weighted"] / total["weighted"] > .78


def test_un_estudio_de_demostracion_no_tiene_procesos(api):  # noqa: F811
    assert api.get("/studies/banco/process-catalog").status_code in (404, 422)
