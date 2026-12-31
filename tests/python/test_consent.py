"""Autorización para compartir datos: se ocultan solo las variables elegidas y solo en los registros que no autorizan."""

import io
import sys
from pathlib import Path

import openpyxl
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_real import LABELS, STUDY, VALUES, api, cases, sav, upload  # noqa: E402, F401

FILE = "a" * 16
HIDE = ["NOMBRE_CLIENTE", "FONO", "COMENT", "P2"]
ASK = dict(waves=["202611"], wave="202611", questions=["P1", "P2"], banners=["sex"])


@pytest.fixture
def ready(api, tmp_path):  # noqa: F811
    """AUTORIZA: 0 a 59 sí, 60 a 89 no y 90 a 99 sin respuesta."""
    data = cases() | dict(AUTORIZA=[1.0] * 60 + [2.0] * 30 + [None] * 10)
    read = upload(api, tmp_path, FILE, data, LABELS | dict(AUTORIZA="¿Autoriza compartir sus respuestas?"), VALUES | dict(AUTORIZA={1.0: "Sí", 2.0: "No"}))
    variables = [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"]) for v in read["variables"]]

    def save(consent=None, keep=variables):
        return api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202611", file=FILE)], variables=keep, consent=consent))
    save.read = read
    return save


def client(api, key: str) -> dict[str, list]:  # noqa: F811
    r = api.post("/exports/excel_client", json=dict(study=key, **ASK))
    assert r.status_code == 200, r.text
    head, *rows = openpyxl.load_workbook(io.BytesIO(r.content))["Base"].iter_rows(values_only=True)
    return {h.rsplit("(", 1)[1][:-1]: [row[i] for row in rows] for i, h in enumerate(head)}


def test_sin_regla_ninguna_variable_se_protege(api, ready):  # noqa: F811
    contact = {v["name"] for v in ready.read["variables"] if v["personal"]}
    assert contact == {"NOMBRE_CLIENTE", "FONO"}  # solo un aviso
    key = ready().json()["key"]
    base = client(api, key)
    assert base["NOMBRE_CLIENTE"] == cases()["NOMBRE_CLIENTE"] and base["FONO"] == cases()["FONO"] and base["D1"][:2] == ["Mujer", "Hombre"]
    assert base["COMENT"][1] == "Llámenme al +56 9 1234 5678"
    check = next(c for c in api.get(f"/studies/{key}/validation/202611").json()["checks"] if c["name"] == "Autorización de datos")
    assert check["severity"] == "warning" and "NOMBRE_CLIENTE" in check["result"]


@pytest.mark.parametrize("values, shown", [(["2"], [*range(60), *range(90, 100)]), (["2", ""], [*range(60)])])
def test_se_oculta_solo_en_quien_no_autoriza(api, ready, tmp_path, values, shown):  # noqa: F811
    free, key = ready().json()["key"], ready(dict(variable="AUTORIZA", values=values, hide=HIDE)).json()["key"]
    before, after = client(api, free), client(api, key)
    for name in before:
        for i in range(100):
            assert after[name][i] == ("No autoriza" if name in HIDE and i not in shown else before[name][i]), (name, i)
    df, _ = sav(api, tmp_path, key)
    assert [i for i, v in enumerate(df["NOMBRE_CLIENTE"].to_list()) if v] == shown == [i for i, v in enumerate(df["FONO"].to_list()) if v is not None]
    # El grupo de NPS no puede decir la nota oculta; el de satisfacción, que no se ocultó, sigue completo.
    assert all(v is None for i, v in enumerate(df["NPS_GRUPO"].to_list()) if i not in shown) and df["CSAT_GRUPO"].null_count() == 5
    # Los resultados agregados no cambian.
    cards = [api.post("/cex", json=dict(study=k, waves=["202611"], wave="202611")).json()["cards"] for k in (free, key)]
    tables = [api.post("/tables", json=dict(study=k, **ASK)).json()["tables"] for k in (free, key)]
    assert cards[0] == cards[1] and tables[0] == tables[1]
    texts = api.get(f"/studies/{key}/open-text/202611?mode=none").json()
    assert texts["answered"] == sum(bool(cases()["COMENT"][i]) for i in shown)
    check = next(c for c in api.get(f"/studies/{key}/validation/202611").json()["checks"] if c["name"] == "Autorización de datos")
    assert check["severity"] == "ok" and check["result"].startswith(f"{100 - len(shown)} registros")


def test_la_base_de_datos_tampoco_los_muestra(api, ready):  # noqa: F811
    url, rule = f"/real/{STUDY}/files/{FILE}", dict(variable="AUTORIZA", values=["2", ""], hide=HIDE)
    page = api.post(f"{url}/records", json=dict(columns=["NOMBRE_CLIENTE", "P1"], limit=100, consent=rule)).json()["rows"]
    assert page[0]["cells"][0] == "Persona inventada 0" and {r["cells"][0] for r in page[60:]} == {"No autoriza"} and page[60]["cells"][1] == "5"
    values = api.post(f"{url}/records", json=dict(variable="NOMBRE_CLIENTE", most=200, consent=rule)).json()["values"]
    assert {v["value"] for v in values} == {f"Persona inventada {i}" for i in range(60)} | {"No autoriza"}
    assert api.post(f"{url}/records", json=dict(variable="NOMBRE_CLIENTE", value="No autoriza", consent=rule)).json()["total"] == 40
    found = {v["name"]: v["answered"] for v in api.post(f"{url}/variables", json=dict(consent=rule)).json()["variables"]}
    assert (found["NOMBRE_CLIENTE"], found["P1"]) == (60, 100)
    # Una ola donde la pregunta o la variable cambiaron de nombre.
    other = dict(variable="PERMISO", values=["2", ""], hide=["CLIENTE"], renamed=dict(PERMISO="AUTORIZA", CLIENTE="NOMBRE_CLIENTE"))
    assert api.post(f"{url}/records", json=dict(variable="NOMBRE_CLIENTE", value="No autoriza", consent=other)).json()["total"] == 40


def test_una_ola_sin_la_pregunta_cuenta_como_sin_respuesta(api, ready, tmp_path):  # noqa: F811
    upload(api, tmp_path, "b" * 16, cases())
    variables = [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"]) for v in ready.read["variables"]]
    waves = [dict(wave="202610", file="b" * 16), dict(wave="202611", file=FILE)]
    for values, hidden in ((["2", ""], 100), (["2"], 0)):
        r = api.post(f"/real/{STUDY}/versions", json=dict(waves=waves, variables=variables, consent=dict(variable="AUTORIZA", values=values, hide=["FONO"])))
        assert r.status_code == 200, r.text
        q = dict(study=r.json()["key"], waves=["202610", "202611"], wave="202610", questions=["P1"], banners=[])
        rows = openpyxl.load_workbook(io.BytesIO(api.post("/exports/excel_client", json=q).content))["Base"].iter_rows(values_only=True)
        assert sum("No autoriza" in row for row in rows) == hidden


def test_reglas_que_no_se_aceptan(api, ready):  # noqa: F811
    assert "identifica" in ready(dict(variable="AUTORIZA", values=["2"], hide=["FOLIO"])).text
    assert "identifica" in ready(dict(variable="AUTORIZA", values=["2"], hide=["AUTORIZA"])).text
    assert "no tiene la variable" in ready(dict(variable="OTRA", values=["2"], hide=["FONO"])).text
    assert ready(dict(variable="AUTORIZA", values=[], hide=["FONO"])).status_code == 422


def test_abiertas_codificadas_ocultas(api, tmp_path):  # noqa: F811
    from crear_dimensions import reasons
    from test_dimensions import crear_dimensions, place, real

    crear_dimensions.write(tmp_path, "uno", 10, ["Norte", "Centro"], repeat=False)
    folder = tmp_path / "studies" / STUDY / "files" / FILE
    folder.parent.mkdir(parents=True)
    place(tmp_path, "uno", FILE).rename(folder)
    real._structure.cache_clear()
    read = api.post(f"/real/{STUDY}/files/{FILE}").json()
    variables = [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"]) for v in read["variables"]]
    rule = dict(variable="CANAL", values=["2"], hide=["P9", "P9_COD{rapidez}"])
    r = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202610", file=FILE)], variables=variables, consent=rule))
    assert r.status_code == 200, r.text
    canal = pl.read_parquet(folder / "responses.parquet")["CANAL"].to_list()
    out = api.post("/process/coded", json=dict(study=r.json()["key"], waves=["202610"], wave="202610", processes=[dict(name="T", tables=[dict(question="P9_COD")])]))
    rows = list(openpyxl.load_workbook(io.BytesIO(out.content))["P9"].iter_rows(min_row=2, values_only=True))
    answered = [i for i in range(300) if reasons(i)]
    assert [(row[3] == "No autoriza", row[4] is None) for row in rows] == [(canal[i] == 2, canal[i] == 2) for i in answered]
