"""Archivos MDD + DDF inventados. El mismo estudio en SPSS y en Dimensions debe dar resultados idénticos."""

import re
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

import polars as pl
import pyreadstat
import pytest
from engine import service
from engine.api.app import app
from engine.readers.dimensions.database import SqliteFile, WideFile, open_database
from engine.readers.dimensions.reader import Category, numbering
from engine.readers.spss import study as real
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parents[1] / "fixtures"))
import crear_dimensions  # noqa: E402
import crear_sav  # noqa: E402

KEY = {"X-Engine-Key": "clave-de-prueba-larga"}
STUDY, SPSS = "0123456789abcdef", "fedcba9876543210"
A, B = "a" * 16, "b" * 16


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE_KEY", KEY["X-Engine-Key"])
    monkeypatch.setenv("ENGINE_DATA", str(tmp_path / "datos"))
    real._built.clear()
    real._structure.cache_clear()
    service.open_text.cache_clear()
    crear_dimensions.write(tmp_path, "uno", 10, ["Norte", "Centro"], repeat=False)
    crear_dimensions.write(tmp_path, "dos", 11, ["Norte", "Centro", "Sur"], repeat=True)
    return TestClient(app, headers=KEY, raise_server_exceptions=False)


def place(tmp_path: Path, name: str, file: str = A) -> Path:
    folder = tmp_path / "datos/studies" / STUDY / "files" / file
    folder.mkdir(parents=True)
    for x in ("mdd", "ddf"):
        shutil.copy(tmp_path / f"{name}.{x}", folder / f"original.{x}")
    return folder


def load(api, tmp_path, name: str, file: str = A):
    place(tmp_path, name, file)
    return api.post(f"/real/{STUDY}/files/{file}")


def change(path: Path, *sql: str) -> None:
    db = sqlite3.connect(path)
    for s in sql:
        db.execute(s)
    db.commit()
    db.close()


def approved(read: dict) -> list[dict]:
    return [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"]) for v in read["variables"] if not v["personal"]]


def test_lee_tipos_grillas_bloques_y_multiples(api, tmp_path):
    r = load(api, tmp_path, "uno")
    assert r.status_code == 200, r.text
    read = r.json()
    v = {x["name"]: x for x in read["variables"]}
    assert read["cases"] == 300
    concepts = {x["concept"]: x["name"] for x in read["variables"] if x["concept"] and x["concept"] != "cex.attribute"}
    assert concepts["cex.satisfaction_overall"] == "P1" and concepts["cex.nps"] == "P2" and concepts["class.sex"] == "Clasificacion.D1"
    assert concepts["core.date"] == "DataCollection.StartTime" and concepts["cex.verbatim"] == "COMENT"
    assert v["P1"]["label"] == "Satisfacción general con el servicio"  # idioma base y sin formato
    assert (v["P1"]["low"], v["P1"]["high"]) == (1, 7) and (v["P2"]["low"], v["P2"]["high"]) == (0, 10)
    grid = [x for x in read["variables"] if x["concept"] == "cex.attribute"]
    assert [x["name"] for x in grid] == ["P4[{espera}].nota", "P4[{amabilidad}].nota", "P4[{solucion}].nota"]
    assert [x["alias"] for x in grid] == ["El tiempo de espera", "La amabilidad del personal", "La solución entregada"]
    assert {x["battery"] for x in grid} == {"P4.nota"}
    # La lista compartida tiene otro número interno por opción: las etiquetas y las notas no se pierden ni se repiten.
    assert v["P1"]["options"] == [["1", "Muy insatisfecho"], *([str(i), str(i)] for i in range(2, 7)), ["7", "Muy satisfecho"]]
    assert v["NOMBRE_CLIENTE"]["personal"] and v["FONO"]["personal"]
    assert v["Clasificacion.D1"]["options"] == [["Hombre", "Hombre"], ["Mujer", "Mujer"]]  # sin números no se inventa un código
    assert v["REGALO"]["options"] == [["0", "No"], ["1", "Sí"]]
    df = pl.read_parquet(tmp_path / "datos/studies" / STUDY / "files" / A / "responses.parquet")
    assert {"NOMBRE_CLIENTE", "FONO"} <= set(df.columns)  # nada se protege solo
    # P6: cuenta (bit 1, o múltiplos de 8), tarjeta (bit 2) y crédito (bit 4) de la posición 0 a 299: contado a mano.
    assert [df[f"P6{{{c}}}"].sum() for c in ("cuenta", "tarjeta", "credito")] == [150 + 38, 150, 148]
    assert df["DataCollection.StartTime"][0] == "2026-10-01"


def test_mismo_estudio_en_spss_y_en_dimensions_da_lo_mismo(api, tmp_path):
    crear_sav.wave(tmp_path / "uno.sav", 10, ["Norte", "Centro"], repeat=False)
    folder = tmp_path / "datos/studies" / SPSS / "files" / A
    folder.mkdir(parents=True)
    shutil.copy(tmp_path / "uno.sav", folder / "original.sav")
    results = []
    for study, read in ((SPSS, api.post(f"/real/{SPSS}/files/{A}").json()), (STUDY, load(api, tmp_path, "uno").json())):
        saved = api.post(f"/real/{study}/versions", json=dict(waves=[dict(wave="202610", file=A)], variables=approved(read), changes=[]))
        assert saved.status_code == 200, saved.text
        assert saved.json()["problems"] == [] and saved.json()["waves"][0]["blocking"] == 0
        df = real._dataset(saved.json()["key"])[0].responses
        columns = [c for c in df.columns if not c.startswith("own_") and c != "id"]
        results.append((df.select(columns), api.post("/cex", json=dict(study=saved.json()["key"], waves=["202610"], wave="202610")).json()))
    (spss, a), (dimensions, b) = results
    assert spss.columns == dimensions.columns and spss.equals(dimensions)
    assert a == b and "cards" in b
    # También el .sav de salida, con sus etiquetas.
    for study in (SPSS, STUDY):
        key = "r" + study + "." + next((tmp_path / "datos/studies" / study / "snapshots").glob("*.json")).stem
        content = api.post("/exports/spss", json=dict(study=key, waves=["202610"], wave="202610", questions=["P1"])).content
        (tmp_path / "salida.sav").write_bytes(content)
        df, meta = pyreadstat.read_sav(str(tmp_path / "salida.sav"), output_format="polars")
        assert df.height == 300 and df["CSAT_GRUPO"].to_list().count(3.0) == 180
        assert "Norte" in {x for v in meta.variable_value_labels.values() for x in v.values()}
    assert "63.15" in str(b)  # 60/95, calculado a mano en crear_sav.py


def test_el_numero_interno_de_las_categorias_no_llega_a_los_codigos(api, tmp_path):
    one, two = load(api, tmp_path, "uno").json(), load(api, tmp_path, "dos", B).json()
    options = [{v["name"]: v["options"] for v in x["variables"]} for x in (one, two)]
    assert [k for k in options[0] if options[0][k] != options[1][k] and k not in ("Respondent.Serial",)] == ["Clasificacion.D2"]
    waves = [dict(wave="202610", file=A), dict(wave="202611", file=B, keep_first=True)]
    saved = api.post(f"/real/{STUDY}/versions", json=dict(waves=waves, variables=approved(one), changes=[])).json()
    # El identificador sugerido es Respondent.Serial, que no se repite aunque el folio sí.
    assert [(w["cases"], len(w["duplicates"])) for w in saved["waves"]] == [(300, 0), (301, 0)]
    by_folio = [v | dict(concept={"Respondent.Serial": None, "FOLIO": "core.id"}.get(v["name"], v["concept"])) for v in approved(one)]
    again = api.post(f"/real/{STUDY}/versions", json=dict(waves=waves, variables=by_folio, changes=[])).json()
    assert [(w["cases"], len(w["duplicates"])) for w in again["waves"]] == [(300, 0), (300, 1)]
    changes = api.get(f"/studies/{saved['key']}/wave-changes").json()["changes"]
    assert [(c["kind"], c["names"]) for c in changes] == [("codes_changed", ["Clasificacion.D2"])]


@pytest.mark.parametrize("sql, message", [
    (['UPDATE L1 SET "P1:C1" = 99999 WHERE ":P0" = 1'], "categoría 99999"),
    (['UPDATE L2 SET "LevelId:L" = 99999 WHERE ":P0" = 1'], "iteración 99999"),
    (['UPDATE L2 SET ":P1" = 99999 WHERE ":P0" = 1'], "sin su encuesta"),
    (['UPDATE L1 SET "P1:C1" = \'abc\' WHERE ":P0" = 1'], "formato que esta versión no reconoce"),
    (['UPDATE L2 SET "LevelId:L" = (SELECT "LevelId:L" FROM L2 WHERE ":P0" = 2) WHERE ":P0" = 1'], "dos veces la misma iteración"),
    (["DELETE FROM L2", "DELETE FROM L1"], "no tiene casos"),
    (["DROP TABLE Levels"], "no tiene las tablas"),
])
def test_un_par_que_no_corresponde_se_rechaza_con_el_motivo(api, tmp_path, sql, message):
    change(tmp_path / "uno.ddf", *sql)
    r = load(api, tmp_path, "uno")
    assert r.status_code == 422 and message in r.text, r.text


def test_archivos_ajenos_o_danados(api, tmp_path):
    ddf, mdd = (tmp_path / "uno.ddf").read_bytes(), (tmp_path / "uno.mdd").read_text("utf-8")
    for i, (data, text, message) in enumerate([
        (b"PK\x03\x04" + b"0" * 50, mdd, "no es de Dimensions"), (ddf[:6000], mdd, "dañado"), (ddf, "no es xml", "no se puede leer"), (ddf, "<xml/>", "no tiene un cuestionario"),
        (ddf, '<!DOCTYPE x [<!ENTITY a "b">]>' + mdd[mdd.index("<xml>"):], "no admitida"), (ddf, mdd.replace('name="P', 'name="Q').replace('"FO', '"XX').replace('"C', '"Z').replace('"NOM', '"X'), "no corresponden"),
    ]):
        (tmp_path / "uno.ddf").write_bytes(data)
        (tmp_path / "uno.mdd").write_text(text, "utf-8")
        r = load(api, tmp_path, "uno", f"{i:016x}")
        assert r.status_code == 422 and message in r.text, (i, r.text)


def test_avisa_entrevistas_de_prueba_y_variables_sin_definicion(api, tmp_path):
    mdd = tmp_path / "uno.mdd"
    test = mdd.read_text("utf-8").split('name="test" value="')[1].split('"')[0]
    change(tmp_path / "uno.ddf", f'UPDATE L1 SET "DataCollection.Status:S" = \';{test};\' WHERE ":P0" <= 4', 'ALTER TABLE L1 ADD "SUELTA:L" INTEGER', 'ALTER TABLE L1 ADD "RARA:Z9"')
    mdd.write_text(mdd.read_text("utf-8").replace("Comentarios sobre", "Comentarios &#x1;sobre"), "utf-8")  # carácter que XML no admite
    read = load(api, tmp_path, "uno").json()
    saved = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202610", file=A)], variables=approved(read), changes=[])).json()
    checks = {c["name"]: c for c in api.get(f"/studies/{saved['key']}/validation/202610").json()["checks"]}
    assert checks["Entrevistas incompletas o de prueba"]["result"].startswith("Test: 4.") and "Test: 4" in checks["Entrevistas incompletas o de prueba"]["result"] and checks["Entrevistas incompletas o de prueba"]["severity"] == "warning"
    assert "SUELTA" in checks["Correspondencia MDD y DDF"]["result"]
    assert "RARA" in checks["Variables no leídas"]["result"]


def test_loops_anidados_y_numericos(api, tmp_path):
    mdd = tmp_path / "uno.mdd"
    inner = ('<loop id="v" name="Visita"><class name="@class"><fields><variable name="minutos" ref="_10"/><loop id="t" name="Tema">'
             '<categories><category name="a"/><category name="b"/></categories><class name="@class"><fields><variable name="nota" ref="_15"/></fields></class></loop></fields></class></loop>')
    text = mdd.read_text("utf-8").replace('<fields name="@fields">', '<fields name="@fields">' + inner).replace("<categorymap>", '<categorymap><categoryid name="a" value="9001"/><categoryid name="b" value="9002"/>')
    mdd.write_text(text, "utf-8")
    seven = text.split('name="_7" value="')[1].split('"')[0]
    change(tmp_path / "uno.ddf", "INSERT INTO Levels VALUES ('L3', 'L1', 'Visita')", "INSERT INTO Levels VALUES ('L4', 'L3', 'Tema')",
           'CREATE TABLE L3 (":P1", ":P0" INTEGER PRIMARY KEY, "LevelId:L", "minutos:L")', "INSERT INTO L3 VALUES (1, 1, 1, 5), (1, 2, 2, 8), (3, 3, 1, 9)",
           'CREATE TABLE L4 (":P2", ":P1", ":P0" INTEGER PRIMARY KEY, "LevelId:L", "nota:C1")', f"INSERT INTO L4 VALUES (1, 2, 1, 9002, {seven})")
    assert load(api, tmp_path, "uno").status_code == 200
    df = pl.read_parquet(tmp_path / "datos/studies" / STUDY / "files" / A / "responses.parquet")
    assert df["Visita[{1}].minutos"].to_list()[:4] == [5, None, 9, None] and df["Visita[{2}].minutos"].to_list()[:2] == [8, None]
    assert df["Visita[{2}].Tema[{b}].nota"].to_list()[:2] == [7, None]
    assert df["Visita[{1}].Tema[{b}].nota"].null_count() == 300


WIDE = Path(__file__).parents[1] / "fixtures/synthetic"


def test_una_tabla_con_mas_de_2000_columnas_se_lee_completa(api, tmp_path):
    from synthetic.crear_ancho import note

    for x in ("mdd", "ddf"):
        shutil.copy(WIDE / f"ancho.{x}", tmp_path)
    db = open_database(tmp_path / "ancho.ddf")
    assert isinstance(db, WideFile) and len(db.columns("L1")) == 2604
    r = load(api, tmp_path, "ancho")
    assert r.status_code == 200, r.text
    assert r.json()["cases"] == 30 and len(r.json()["variables"]) == 2602
    df = pl.read_parquet(tmp_path / "datos/studies" / STUDY / "files" / A / "responses.parquet")
    for i in range(2600):
        assert df[f"Q{i}"].to_list() == [note(c, i) for c in range(30)], i
    assert df["COMENTARIO"].to_list() == [("Comentario ñandú %d " % c * (c % 5 * 40)).strip() or None for c in range(30)]


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
@pytest.mark.parametrize("page, key", [(512, "INTEGER PRIMARY KEY"), (4096, "INTEGER"), (65536, "INTEGER NOT NULL PRIMARY KEY")])
def test_el_lector_propio_coincide_con_sqlite(tmp_path, encoding, page, key):
    path = tmp_path / "x.ddf"
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA page_size = {page}")
    db.execute(f"PRAGMA encoding = '{encoding}'")
    db.execute(f'CREATE TABLE L1 ([:P1] INTEGER, [:P0] {key}, "raro ""x"", (y):X" TEXT, [r:D] REAL, `w`, {", ".join(f"[c{i}:L]" for i in range(300))})')
    values = [None, 0, 1, -1, 127, -129, 40000, 2**23, -(2**40), 2**63 - 1, -(2**63), .5, -1e300, "", "ñá€😀", "z" * 3000, b"\x00\x01"]
    for i in range(80):
        db.execute(f"INSERT INTO L1 VALUES ({', '.join('?' * 305)})", [i, (i * 37) % 80 + 1, str(values[i % 17])[:900], i / 3, *(values[(i * 7 + j) % 17] for j in range(301))])
    db.execute("DELETE FROM L1 WHERE rowid % 7 = 0")
    db.execute("ALTER TABLE L1 ADD COLUMN [tarde:L] INTEGER")
    db.commit()
    db.close()
    one, two = SqliteFile(path), WideFile(path)
    names = one.columns("L1")
    assert two.columns("L1") == names and two.tables() == one.tables()
    for part in (names[:200], names[200:], names[5:9], [names[3], names[1]]):
        assert two.rows("L1", part, [":P0"]) == one.rows("L1", part, [":P0"])
    one.close()


def test_dzf(api, tmp_path):
    direct = load(api, tmp_path, "uno").json()
    folder = place(tmp_path, "uno", B)
    (folder / "original.ddf").unlink()
    with zipfile.ZipFile(folder / "original.dzf", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp_path / "uno.ddf", "uno.ddf")
        z.writestr("DataVersionInfo", "1")
    r = api.post(f"/real/{STUDY}/files/{B}")
    assert r.status_code == 200 and r.json() == direct
    assert sorted(x.name for x in folder.iterdir()) == ["meta.json", "original.dzf", "original.mdd", "responses.parquet"]  # sin copia descomprimida
    (folder / "original.dzf").write_bytes(b"PK otro formato")
    r = api.post(f"/real/{STUDY}/files/{B}")
    assert r.status_code == 422 and "no se puede descomprimir" in r.text


def test_codigo_de_cada_categoria():
    def make(*items):
        return [Category(n, label, None, f, None) for n, label, *rest in items for f in [rest[0] if rest else None]]

    assert numbering(make(("_1", "0"), ("_2", "1"), ("_3", "2 Mucho"))) == {"_1": 0, "_2": 1, "_3": 2}
    assert numbering(make(("_1", "18 a 24"), ("_2", "25 a 34"))) == {"_1": 1, "_2": 2}
    assert numbering(make(("malo", "Malo", "1"), ("bueno", "Bueno", "5"), ("dk", "No lo sé", None))) == {"malo": 1, "bueno": 5, "dk": 99}
    assert numbering(make(("n", "Norte", None), ("s", "Sur", None))) is None
    assert numbering(make(("n", "Norte", "1"), ("s", "Sur", "1"))) is None


WORDS = "Cero Uno Dos Tres Cuatro Cinco Seis Siete Ocho Nueve Diez".split()


@pytest.mark.parametrize("write", [
    lambda i: (f"_{i + 1}", f"{i}.- Con toda seguridad" if i in (0, 10) else f"{i}.-"),
    lambda i: (f"Diez_{i}", "Con toda seguridad" if i else "De ninguna manera"),
    lambda i: (f"_{i}_nota", f"Opción {chr(65 + i)}"),
    lambda i: (f"cat{chr(65 + i)}", f"Nota {i}"),
    lambda i: (WORDS[i], WORDS[i]),
    lambda i: (f"c{chr(65 + i)}", f"{WORDS[i]} (con toda seguridad)"),
    lambda i: (f"lsDiez1_{i}", f"({i}) texto"),
])
def test_formas_de_escribir_una_escala_de_0_a_10(write):
    items = [write(i) for i in range(11)]
    categories = [Category(n, label, None, None, None) for n, label in items]
    assert numbering(categories) == {n: i for i, (n, _) in enumerate(items)}
    # Una opción sin número no impide leer las notas: queda aparte, por confirmar.
    assert numbering([*categories, Category("Rechaza", "Rechaza responder", None, None, None)]) == {n: i for i, (n, _) in enumerate(items)} | {"Rechaza": 99}


def test_un_tramo_o_una_lista_no_se_convierte_en_nota():
    for items in (["18 a 24", "25 a 34", "35 a 44"], ["Entre 1 y 3", "Entre 4 y 6", "Entre 7 y 9"], ["Norte", "Centro", "Sur"], ["Local 12", "Local 45", "Local 78"]):
        assert numbering([Category(f"c{chr(65 + i)}", label, None, None, None) for i, label in enumerate(items)]) is None


def test_el_rechazo_dice_como_estan_escritas_las_categorias(api, tmp_path):
    read = load(api, tmp_path, "uno").json()
    variables = [v | dict(concept="cex.ces", low=0, high=10) if v["name"] == "Clasificacion.D1" else v for v in approved(read)]
    r = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202610", file=A)], variables=variables, changes=[]))
    assert r.status_code == 422 and "Hombre = «Hombre»" in r.text


def test_los_casos_pueden_usar_el_numero_de_la_lista(api, tmp_path):
    ids = dict(re.findall(r'categoryid name="([^"]+)" value="(\d+)"', (tmp_path / "uno.mdd").read_text("utf-8")))
    change(tmp_path / "uno.ddf", *(f'UPDATE L1 SET "P1:C1" = {ids[f"escala7.{c}"]} WHERE "P1:C1" = {ids[c]}' for c in [f"_{i}" for i in range(1, 8)] + ["ns"]))
    load(api, tmp_path, "uno")
    df = pl.read_parquet(tmp_path / "datos/studies" / STUDY / "files" / A / "responses.parquet")
    assert df["P1"].to_list() == crear_sav.cases(10, ["Norte", "Centro"], False)["P1"]


def test_entrevista_sin_completar(api, tmp_path):
    ids = dict(re.findall(r'categoryid name="([^"]+)" value="(\d+)"', (tmp_path / "uno.mdd").read_text("utf-8")))
    change(tmp_path / "uno.ddf", f"UPDATE L1 SET \"DataCollection.Status:S\" = ';{ids['active']};' WHERE \":P0\" <= 3")
    read = load(api, tmp_path, "uno").json()
    assert any("Active: 3." in n[1] and n[2] == "warning" for n in real._structure(STUDY, A)["notes"]) and read["cases"] == 300


@pytest.mark.parametrize("name, value, personal", [
    ("CL_FONO1", "223456789", True), ("CL_PhoneNumber2", "10912345678", True), ("CL_NOMBRE2", "Persona", True), ("CONTACTO", "912345678", True), ("CL_COD", "56912345678", True),
    ("CL_ID", "202512345678", False), ("FOLIO_X", "123456789", False), ("RANSEED", "-1234567890", False),
])
def test_telefonos_guardados_como_texto(name, value, personal):
    from engine.readers.spss.reader import is_personal
    assert is_personal(name, name, pl.Series([value] * 20), False) is personal


def test_el_informe_trae_la_lista_completa_de_variables_vacias(api, tmp_path):
    read = load(api, tmp_path, "uno").json()
    key = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202610", file=A)], variables=approved(read), changes=[])).json()["key"]
    check = {c["name"]: c for c in api.get(f"/studies/{key}/validation/202610").json()["checks"]}
    empty = check["Variables vacías"]
    assert empty["items"] == [f"RESERVA{i}" for i in range(1, 9)] and empty["result"].endswith("y 2 más sin respuestas")
    assert check["Casos"]["items"] == []
