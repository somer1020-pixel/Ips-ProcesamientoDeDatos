"""Archivos SPSS con casos inventados. Las cifras esperadas se calcularon a mano, fuera del motor."""

import datetime as dt
import io
import json

import openpyxl
import polars as pl
import pyreadstat
import pytest
from engine import service
from engine.api.app import app
from engine.exporters import catalog, spss
from engine.readers.spss import study as real
from engine.readers.spss.suggest import short_names
from fastapi.testclient import TestClient

KEY = {"X-Engine-Key": "clave-de-prueba-larga"}
STUDY = "0123456789abcdef"
ENDS = {1.0: "Muy insatisfecho", 7.0: "Muy satisfecho", 99.0: "No sabe / No responde"}


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE_KEY", KEY["X-Engine-Key"])
    monkeypatch.setenv("ENGINE_DATA", str(tmp_path))
    real._built.clear()
    real._structure.cache_clear()
    service.open_text.cache_clear()
    return TestClient(app, headers=KEY, raise_server_exceptions=False)


def cases(n: int = 100) -> dict[str, list]:
    """100 casos: 50 con 7, 10 con 6, 15 con 5, 20 con 3 y 5 con 99. NPS: 40 con 10, 30 con 8, 20 con 6 y 10 vacíos."""
    return dict(FOLIO=[float(i + 1) for i in range(n)], FECHA=[dt.date(2026, 11, 1 + i % 28) for i in range(n)],
                NOMBRE_CLIENTE=[f"Persona inventada {i}" for i in range(n)], FONO=[912345000.0 + i for i in range(n)],
                P1=([7.0] * 50 + [6.0] * 10 + [5.0] * 15 + [3.0] * 20 + [99.0] * 5)[:n], P2=([10.0] * 40 + [8.0] * 30 + [6.0] * 20 + [None] * 10)[:n],
                P4_1=[float(1 + i % 7) for i in range(n)], P4_2=[float(7 - (i * 3) % 7) for i in range(n)],
                D1=[1.0 if i % 2 else 2.0 for i in range(n)], D2=[1.0 + i % 3 for i in range(n)], REGALO=[1.0 + i % 2 for i in range(n)],
                POND=[1.0] * n, COMENT=[["Muy buena atención", "Llámenme al +56 9 1234 5678", ""][i % 3] for i in range(n)])


LABELS = dict(FOLIO="Folio de la encuesta", FECHA="Fecha de la entrevista", NOMBRE_CLIENTE="Nombre", FONO="Teléfono", P1="Satisfacción general con el servicio",
              P2="¿Qué tan probable es que recomiende la empresa?", P4_1="Satisfacción con: el tiempo de espera", P4_2="Satisfacción con: la amabilidad del personal",
              D1="Sexo", D2="Zona", REGALO="¿Recibió un regalo?", POND="Ponderador", COMENT="Comentarios sobre su experiencia")
VALUES = dict(P1=ENDS, P4_1=ENDS, P4_2=ENDS, D1={1.0: "Hombre", 2.0: "Mujer"}, D2={1.0: "Norte", 2.0: "Centro", 3.0: "Sur"}, REGALO={1.0: "Sí", 2.0: "No"})


def upload(api, tmp_path, file: str, data: dict, labels=None, values=None, zsav=False, **extra) -> dict:
    folder = tmp_path / "studies" / STUDY / "files" / file
    folder.mkdir(parents=True)
    path = folder / ("original.zsav" if zsav else "original.sav")
    pyreadstat.write_sav(pl.DataFrame(data), str(path), column_labels=labels or LABELS, variable_value_labels={k: v for k, v in (values or VALUES).items() if k in data}, compress=zsav, **extra)
    r = api.post(f"/real/{STUDY}/files/{file}")
    assert r.status_code == 200, r.text
    return r.json()


def approve(suggested: dict, **changes) -> list[dict]:
    out = []
    for v in suggested["variables"]:
        if not v["personal"]:
            out.append(dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"]) | changes.get(v["name"], {}))
    return out


def save(api, variables: list[dict], waves: list[dict], changes=()):
    return api.post(f"/real/{STUDY}/versions", json=dict(waves=waves, variables=variables, changes=list(changes)))


F1, F2 = "a" * 16, "b" * 16


@pytest.fixture
def one(api, tmp_path):
    s = upload(api, tmp_path, F1, cases())
    r = save(api, approve(s), [dict(wave="202611", file=F1)])
    assert r.status_code == 200, r.text
    return s, r.json()


def test_suggestions_follow_labels_names_and_scales(one):
    found = {v["name"]: v for v in one[0]["variables"]}
    assert {k: found[k]["concept"] for k in ("FOLIO", "FECHA", "P1", "P2", "P4_1", "P4_2", "D1", "D2", "REGALO", "POND", "COMENT")} == {
        "FOLIO": "core.id", "FECHA": "core.date", "P1": "cex.satisfaction_overall", "P2": "cex.nps", "P4_1": "cex.attribute", "P4_2": "cex.attribute",
        "D1": "class.sex", "D2": "class.zone", "REGALO": None, "POND": "core.weight", "COMENT": "cex.verbatim"}
    assert (found["P1"]["low"], found["P1"]["high"], found["P2"]["low"], found["P2"]["high"]) == (1, 7, 0, 10)
    assert (found["P4_1"]["alias"], found["P4_2"]["alias"]) == ("El tiempo de espera", "La amabilidad del personal")
    assert found["NOMBRE_CLIENTE"]["personal"] and found["FONO"]["personal"]


def test_indicators_match_hand_calculation(api, one):
    d = api.post("/cex", json=dict(study=one[1]["key"], waves=["202611"], wave="202611")).json()
    c = d["cards"]
    assert c["csat"]["n"] == 95 and c["csat"]["top"] == pytest.approx(100 * 60 / 95) and c["net"]["net"] == pytest.approx(100 * (60 - 20) / 95)
    assert c["csat"]["mean"] == pytest.approx((50 * 7 + 10 * 6 + 15 * 5 + 20 * 3) / 95)
    assert c["nps"]["n"] == 90 and c["nps"]["net"] == pytest.approx(100 * (40 - 20) / 90)
    assert "ces" not in c and d["by_channel"] == [] and [z["name"] for z in d["by_zone"]] == ["Norte", "Centro", "Sur"]
    assert d["about"]["synthetic"] is False


def test_personal_data_is_never_copied(api, one, tmp_path):
    folder = tmp_path / "studies" / STUDY
    assert {"NOMBRE_CLIENTE", "FONO"}.isdisjoint(pl.read_parquet(folder / "files" / F1 / "responses.parquet").columns)
    q = dict(study=one[1]["key"], waves=["202611"], wave="202611", questions=["P1", "P2", "REGALO"], banners=["sex", "v:REGALO"])
    outputs = {k: api.post(f"/exports/{k}", json=q) for k in catalog.EXPORTERS}
    assert all(r.status_code == 200 for r in outputs.values())
    text = json.dumps([[str(c) for c in row] for k in ("excel_client", "excel_tables") for s in openpyxl.load_workbook(io.BytesIO(outputs[k].content), read_only=True)
                       for row in s.iter_rows(values_only=True)]) + outputs["html"].text
    assert "Persona inventada" not in text and "912345" not in text and "sintéticos" not in text and "Llámenme" not in text
    groups = api.get(f"/studies/{one[1]['key']}/open-text/202611").json()["groups"]
    assert "1234" not in json.dumps(groups) and all(g["suggested"] is None for g in groups)
    import base64
    rows = api.post("/consistency", json=dict(query=dict(study=one[1]["key"], waves=["202611"], wave="202611"),
                    files={k: base64.b64encode(outputs[k].content).decode() for k in ("excel_tables", "spss", "html", "pptx")})).json()
    assert [r["name"] for r in rows] == ["NPS", "CSAT, Top 2 Box", "Satisfacción neta"] and all(r["match"] and r["complete"] for r in rows)


def sav(api, tmp_path, key: str, wave: str = "202611", **q):
    r = api.post("/exports/spss", json=dict(study=key, waves=[wave], wave=wave, questions=["P1"]) | q)
    assert r.status_code == 200, r.text
    path = tmp_path / "salida.sav"
    path.write_bytes(r.content)
    return pyreadstat.read_sav(str(path), user_missing=True, output_format="polars")


def test_spss_output_round_trip(api, one, tmp_path):
    df, meta = sav(api, tmp_path, one[1]["key"])
    origin = cases()
    assert df.columns == ["FOLIO", "FECHA", "P1", "P2", "P4_1", "P4_2", "D1", "D2", "REGALO", "POND", "COMENT", "OLA", "PESO", "NPS_GRUPO", "CSAT_GRUPO"]
    for name in ("FOLIO", "FECHA", "P1", "P2", "P4_1", "D1", "D2", "REGALO"):
        assert df[name].to_list() == origin[name], name
    assert df["COMENT"].to_list()[:3] == ["Muy buena atención", "Llámenme al [dato personal]", ""]
    assert meta.column_names_to_labels["P2"] == LABELS["P2"] and meta.variable_value_labels["P1"] == ENDS and meta.variable_value_labels["D2"] == VALUES["D2"]
    assert meta.missing_ranges["P1"] == [dict(lo=99.0, hi=99.0)] and "P2" not in meta.missing_ranges
    # A mano: 40 promotores, 30 neutros, 20 detractores y 10 sin respuesta.
    assert [df["NPS_GRUPO"].to_list().count(x) for x in (3.0, 2.0, 1.0, None)] == [40, 30, 20, 10]
    assert [df["CSAT_GRUPO"].to_list().count(x) for x in (3.0, 2.0, 1.0, None)] == [60, 15, 20, 5]
    assert set(df["OLA"]) == {202611.0} and set(df["PESO"]) == {1.0}
    weighted, _ = sav(api, tmp_path, one[1]["key"], weights={"202611": dict(method="rim", targets={"Sexo": {"Hombre": 40, "Mujer": 60}})})
    assert weighted.filter(pl.col("D1") == 1)["PESO"].to_list() == pytest.approx([.8] * 50)


def test_spss_output_follows_mapping_and_deletions(api, tmp_path):
    s = upload(api, tmp_path, F1, cases() | {"FOLIO": [1.0, 1.0, *[float(i) for i in range(3, 101)]]})
    variables = [v for v in approve(s) if v["name"] not in ("REGALO", "COMENT")]
    r = save(api, variables, [dict(wave="202611", file=F1, keep_first=True, drop=[4, 5])]).json()
    df, _ = sav(api, tmp_path, r["key"])
    assert df["FOLIO"].to_list() == [1.0, 3.0, 4.0, *[float(i) for i in range(7, 101)]] and not {"REGALO", "COMENT"} & set(df.columns)
    # Un archivo leído antes de guardar todas las etiquetas las toma del original.
    path = tmp_path / "studies" / STUDY / "files" / F1 / "meta.json"
    old = json.loads(path.read_text("utf-8"))
    for v in old["variables"]:
        v.pop("labels", None)
    path.write_text(json.dumps(old), "utf-8")
    real._structure.cache_clear()
    assert sav(api, tmp_path, r["key"])[1].variable_value_labels["P1"] == ENDS


@pytest.fixture
def quarter(api, tmp_path):
    """Octubre: 100 casos, todos promotores y hombres. Noviembre: 300 casos, 150 detractores; 60 hombres y 240 mujeres. Diciembre no está cargado."""
    def wave(month: int, n: int, nps: list[float], sex: list[float]) -> dict:
        big = {k: (v * 3)[:n] for k, v in cases().items()}
        return big | {"FOLIO": [month * 1000.0 + i for i in range(n)], "FECHA": [dt.date(2026, month, 5)] * n, "P2": nps, "D1": sex}
    first = upload(api, tmp_path, F1, wave(10, 100, [10.0] * 100, [1.0] * 100))
    upload(api, tmp_path, F2, {k: v for k, v in wave(11, 300, [3.0] * 150 + [10.0] * 150, [1.0] * 60 + [2.0] * 240).items() if k != "REGALO"})
    waves = [dict(wave="202610", file=F1), dict(wave="202611", file=F2)]
    r = save(api, approve(first), waves).json()
    found = api.get(f"/studies/{r['key']}/wave-changes").json()["changes"]
    r = save(api, approve(first), waves, [dict(wave="202611", kind=c["kind"], names=c["names"], resolution=c["suggestion"]) for c in found]).json()
    return dict(study=r["key"], waves=["202610", "202611"], wave="202611", period="q")


def test_quarter_is_one_dataset_and_not_an_average(api, quarter):
    d = api.post("/cex", json=quarter).json()
    # 250 promotores y 150 detractores de 400: 25. El promedio de los dos meses daría (100 + 0) / 2 = 50.
    assert d["cases"] == 400 and d["cards"]["nps"]["net"] == pytest.approx(25) and d["waves"] == ["202610", "202611"]
    assert d["reference"] is None and d["cards"]["nps"]["delta"] is None
    assert [(t["wave"], t["nps"]) for t in d["trend"]] == [("2026T4", pytest.approx(25))]
    assert api.post("/cex", json=quarter | dict(wave="202610")).json()["cards"] == d["cards"]
    table = api.post("/tables", json=quarter | dict(questions=["P2"])).json()["tables"][0]
    assert table["columns"][0]["n"] == 400
    assert api.post("/drivers", json=quarter).json()["total"] == 400


def test_quarter_has_its_own_weight(api, quarter, tmp_path):
    own = dict(method="rim", targets={"Sexo": {"Hombre": 50, "Mujer": 50}})
    request = dict(study=quarter["study"], wave="202611", period="q", waves=quarter["waves"])
    r = api.post("/weighting", json=request | own).json()
    assert r["cases"] == 400 and [round(x["unweighted"]) for x in r["rows"]] == [40, 60] and [x["weighted"] for x in r["rows"]] == pytest.approx([50, 50])
    assert [x["unweighted"] for x in api.get(f"/studies/{quarter['study']}/weight-options/202611?waves=202610,202611").json()["variables"][0]["rows"]] == [40, 60]
    q = quarter | dict(weights={"2026T4": own})
    # A mano: 160 hombres pesan 1,25 y 240 mujeres 0,8333. Detractores: 60 hombres y 90 mujeres = 75 + 75 de 400.
    assert api.post("/cex", json=q).json()["cards"]["nps"]["net"] == pytest.approx(25)
    data = api.post("/cex", json=q | dict(weights={"2026T4": dict(method="rim", targets={"Sexo": {"Hombre": 64, "Mujer": 36}})})).json()
    assert data["cards"]["nps"]["net"] == pytest.approx(100 - 2 * 100 * (60 * 1.6 + 90 * .6) / 400)
    # El peso del trimestre no toca la ola, ni otro periodo con las mismas encuestas.
    plain = {p: api.post("/cex", json=quarter | dict(period=p)).json() for p in ("wave", "m3")}
    assert {p: api.post("/cex", json=q | dict(period=p)).json() for p in plain} == plain
    # Sin peso propio, cada encuesta conserva el de su ola.
    waves = {"202611": dict(method="rim", targets={"Sexo": {"Hombre": 50, "Mujer": 50}})}
    kept = api.post("/weighting", json=request | dict(method="waves", weights=waves)).json()
    assert kept["diagnostics"]["maximum"] == pytest.approx(2.5) and kept["diagnostics"]["converged"]
    both = api.post("/cex", json=quarter | dict(weights=waves)).json()
    assert both["cards"]["nps"]["net"] == pytest.approx(100 - 2 * 100 * (60 * 2.5 + 90 * .625) / 400)
    # Unas metas que ya no sirven se avisan con el nombre del periodo.
    bad = api.post("/cex", json=quarter | dict(weights={"2026T4": dict(method="rim", targets={"Sexo": {"Hombre": 100}})}))
    assert bad.status_code == 422 and "T4 2026" in bad.text


def test_quarter_outputs_hold_every_survey(api, quarter, tmp_path):
    q = quarter | dict(questions=["P1", "P2"], weights={"2026T4": dict(method="rim", targets={"Sexo": {"Hombre": 50, "Mujer": 50}})})
    import base64
    files = {k: api.post(f"/exports/{k}", json=q).content for k in ("excel_tables", "spss", "html", "pptx")}
    rows = api.post("/consistency", json=dict(query=q, files={k: base64.b64encode(v).decode() for k, v in files.items()})).json()
    assert len(rows) == 3 and all(x["match"] and x["complete"] for x in rows)
    (tmp_path / "t.sav").write_bytes(files["spss"])
    df, meta = pyreadstat.read_sav(str(tmp_path / "t.sav"), output_format="polars")
    assert df["OLA"].to_list() == [202610.0] * 100 + [202611.0] * 300 and "T4 2026" in meta.file_label
    assert df["REGALO"].null_count() == 300 and df["PESO"].sum() == pytest.approx(400) and meta.variable_value_labels["D1"] == VALUES["D1"]
    book = openpyxl.load_workbook(io.BytesIO(files["excel_tables"]))
    assert "T4 2026" in book["Índice"]["A1"].value and "T4 2026" in files["html"].decode()
    client = openpyxl.load_workbook(io.BytesIO(api.post("/exports/excel_client", json=q).content))["Base"]
    assert client.max_row == 401


def test_stacked_waves_with_different_types():
    a = [spss.Column("X", "x", pl.Series([1.0, 2.0]), {1.0: "Uno"}, [2.0])]
    b = [spss.Column("X", "equis", pl.Series(["b"]), {"b": "Be"}), spss.Column("Y", "y", pl.Series([5.0]))]
    x, y = spss.stack([a, b])
    assert x.values.to_list() == ["1", "2", "b"] and x.labels == {"1": "Uno", "b": "Be"} and x.label == "equis" and y.values.to_list() == [None, None, 5.0]


def test_spss_names_and_missing_codes():
    assert spss.names(["P1", "p1", "P4[{espera}].nota", "1a", "to", "Año", "x" * 80, "x" * 80 + "z", "{}"]) == [
        "P1", "p1_2", "P4_espera_.nota", "V_1a", "to_2", "Año", "x" * 60, "x" * 56 + "_2", "VAR"]
    column = lambda values, missing, ranges=(): spss.Column("P", "P", pl.Series(values), {}, list(missing), list(ranges))  # noqa: E731
    assert spss._missing(column([1.0, 7.0], [99.0, 98.0, 99.0])) == [98.0, 99.0]
    assert spss._missing(column([1.0, 7.0], [96.0, 97.0, 98.0, 99.0])) == [dict(lo=96.0, hi=99.0)]
    assert spss._missing(column([1.0, 7.0], [-1.0, 97.0, 98.0, 99.0])) == [dict(lo=97.0, hi=99.0), -1.0]
    assert spss._missing(column([1.0], [], [(90.0, 99.0)])) == [dict(lo=90.0, hi=99.0)]
    with pytest.raises(ValueError, match="más códigos"):
        spss._missing(column([1.0, 5.0, 95.5, 97.5], [-1.0, 95.0, 97.0, 99.0]))


def test_own_variable_is_a_question_and_a_banner(api, one):
    q = dict(study=one[1]["key"], waves=["202611"], wave="202611", questions=["REGALO", "P1"], banners=["v:REGALO"])
    t = api.post("/tables", json=q).json()["tables"]
    assert [c["value"] for c in (r["cells"][0] for r in t[0]["rows"])] == pytest.approx([50, 50])
    assert [c["n"] for c in t[0]["columns"]] == [100, 50, 50]


def test_problems_block_the_wave(api, tmp_path):
    data = cases() | {"FOLIO": [1.0, 1.0, None, *[float(i) for i in range(3, 100)]], "POND": [0.0, *[1.0] * 99]}
    s = upload(api, tmp_path, F1, data)
    r = save(api, approve(s), [dict(wave="202611", file=F1)]).json()
    assert r["waves"][0]["blocking"] == 3 and r["waves"][0]["duplicates"] == ["1"]
    report = api.get(f"/studies/{r['key']}/validation/202611").json()
    assert {c["name"] for c in report["checks"] if c["severity"] == "blocking"} == {"ID vacío", "ID duplicados", "Peso del archivo"}
    kept = save(api, approve(s), [dict(wave="202611", file=F1, keep_first=True)]).json()
    assert kept["waves"][0]["cases"] == 99 and kept["waves"][0]["blocking"] == 2


def test_missing_identifier_blocks(api, one):
    variables = [v for v in approve(one[0]) if v["name"] != "FOLIO"]
    assert save(api, variables, [dict(wave="202611", file=F1)]).json()["waves"][0]["blocking"] == 1


def test_scales_without_a_definition_need_explicit_cuts(api, tmp_path):
    data = cases() | {"P1": [float(1 + i % 5) for i in range(100)]}
    s = upload(api, tmp_path, F1, data, values=VALUES | {"P1": {1.0: "Muy malo", 5.0: "Muy bueno"}})
    waves = [dict(wave="202611", file=F1)]
    r = save(api, approve(s), waves)
    assert r.status_code == 422 and "cortes" in r.json()["detail"]
    key = save(api, approve(s, P1=dict(top=[4, 5], bottom=[1, 2])), waves).json()["key"]
    c = api.post("/cex", json=dict(study=key, waves=["202611"], wave="202611")).json()["cards"]
    assert c["csat"]["top"] == pytest.approx(40) and c["net"]["net"] == pytest.approx(0)
    # Escala invertida: 1 es la mejor nota.
    key = save(api, approve(s, P1=dict(top=[1, 1], bottom=[4, 5], reverse=True)), waves).json()["key"]
    c = api.post("/cex", json=dict(study=key, waves=["202611"], wave="202611")).json()["cards"]
    assert c["csat"]["top"] == pytest.approx(20) and c["csat"]["bottom"] == pytest.approx(40)
    assert save(api, approve(s, P1=dict(top=[4, 5], bottom=[3, 4])), waves).status_code == 422


def test_unlabeled_special_code_is_proposed_and_never_counts(api, tmp_path):
    data = cases() | {"P4_1": [99.0] * 30 + [7.0] * 35 + [1.0] * 35}
    s = upload(api, tmp_path, F1, data, values=VALUES | {"P4_1": {1.0: "Muy malo", 7.0: "Muy bueno"}})
    v = next(v for v in s["variables"] if v["name"] == "P4_1")
    assert v["suspects"] == ["99"] and (v["low"], v["high"]) == (1, 7)
    loose = save(api, approve(s), [dict(wave="202611", file=F1)]).json()
    assert loose["waves"][0]["blocking"] == 1  # 30% fuera de escala: hay que decidir
    r = save(api, approve(s, P4_1=dict(missing=[99])), [dict(wave="202611", file=F1)]).json()
    assert r["waves"][0]["blocking"] == 0
    a = api.post("/cex", json=dict(study=r["key"], waves=["202611"], wave="202611")).json()["attributes"][0]
    assert a["n"] == 70 and a["top"] == pytest.approx(50)


def test_user_missing_and_zsav(api, tmp_path):
    s = upload(api, tmp_path, F1, cases() | {"P2": [10.0] * 60 + [97.0] * 40}, zsav=True, missing_ranges={"P2": [{"lo": 97, "hi": 99}]})
    r = save(api, approve(s), [dict(wave="202611", file=F1)]).json()
    c = api.post("/cex", json=dict(study=r["key"], waves=["202611"], wave="202611")).json()["cards"]["nps"]
    assert c["n"] == 60 and c["net"] == pytest.approx(100)


def test_a_new_category_is_not_a_new_scale(api, tmp_path):
    first = upload(api, tmp_path, F1, cases())
    data = cases() | {"FECHA": [dt.date(2026, 12, 5)] * 100, "D2": [1.0 + i % 4 for i in range(100)]}
    upload(api, tmp_path, F2, data, values=VALUES | {"D2": {1.0: "Norte", 2.0: "Centro", 3.0: "Sur", 4.0: "Austral"}})
    waves = [dict(wave="202611", file=F1), dict(wave="202612", file=F2)]
    r = save(api, approve(first), waves).json()
    found = api.get(f"/studies/{r['key']}/wave-changes").json()["changes"]
    assert [(c["title"], c["names"], c["suggestion"]) for c in found] == [("Opciones agregadas", ["D2"], "Equivalent")]


def test_second_wave_rename_recode_and_scale(api, tmp_path):
    first = upload(api, tmp_path, F1, cases())
    data = cases() | {"FECHA": [dt.date(2026, 12, 5)] * 100, "D1": [2.0 if i % 2 else 1.0 for i in range(100)]}
    data["P2_NUEVA"] = data.pop("P2")
    labels = {**LABELS, "P2_NUEVA": LABELS["P2"]}
    values = VALUES | {"D1": {1.0: "Mujer", 2.0: "Hombre"}}
    upload(api, tmp_path, F2, data, labels=labels, values=values)
    waves = [dict(wave="202611", file=F1), dict(wave="202612", file=F2)]
    r = save(api, approve(first), waves).json()
    found = {c["kind"]: c for c in api.get(f"/studies/{r['key']}/wave-changes").json()["changes"]}
    assert set(found) == {"renamed", "codes_changed"}
    done = [dict(wave="202612", kind=c["kind"], names=c["names"], resolution=c["suggestion"]) for c in found.values()]
    r = save(api, approve(first), waves, done).json()
    assert api.get(f"/studies/{r['key']}/wave-changes").json()["changes"] == []
    q = dict(study=r["key"], waves=["202611", "202612"], wave="202612")
    d = api.post("/cex", json=q).json()
    assert d["cards"]["nps"]["n"] == 90 and d["cards"]["nps"]["delta"]["difference"] == pytest.approx(0)
    t = api.post("/tables", json=q | dict(questions=["D1"], banners=[])).json()["tables"][0]
    assert [x["label"] for x in t["rows"]] == ["Hombre", "Mujer"] and [c["n"] for c in t["columns"]] == [100]
    # En la salida SPSS la segunda ola usa los nombres y los códigos de la primera.
    df, meta = sav(api, tmp_path, r["key"], "202612")
    assert df["P2"].to_list() == cases()["P2"] and "P2_NUEVA" not in df.columns
    assert df["D1"].to_list() == cases()["D1"] and meta.variable_value_labels["D1"] == VALUES["D1"]
    # Declararla nueva deja la ola anterior como «no se preguntó», nunca 0%.
    r = save(api, approve(first), waves, [dict(wave="202612", kind="text_changed", names=["P1"], resolution="New"), *done]).json()
    trend = api.post("/cex", json=q | dict(study=r["key"])).json()["trend"]
    assert trend[0]["top"] is None and trend[1]["top"] is not None
    bad = save(api, approve(first), waves, [dict(wave="202612", kind="scale_changed", names=["P1"], resolution="Recode")])
    assert bad.status_code == 422


def test_weights_use_targets_from_the_person(api, one):
    base = dict(study=one[1]["key"], wave="202611")
    assert api.post("/weighting", json=base | dict(method="rim")).status_code == 422
    r = api.post("/weighting", json=base | dict(method="rim", targets={"Sexo": {"Hombre": 40, "Mujer": 60}})).json()
    assert r["diagnostics"]["converged"] and [x["weighted"] for x in r["rows"]] == pytest.approx([40, 60])
    cells = api.get(f"/studies/{base['study']}/weight-options/202611").json()
    assert [v["name"] for v in cells["variables"]] == ["Sexo", "Zona"] and cells["has_weight"]
    assert api.post("/weighting", json=base | dict(method="none")).json()["diagnostics"]["efficiency"] == pytest.approx(100)


@pytest.mark.parametrize("path", ["/real/../x/files/" + F1, f"/real/{STUDY}/files/..", "/real/zz/files/" + F1, f"/real/{STUDY}/files/" + "c" * 16])
def test_paths_cannot_leave_the_folder(api, path):
    assert api.post(path).status_code in (404, 405, 422)


def test_unreadable_file_is_a_clear_error(api, tmp_path):
    folder = tmp_path / "studies" / STUDY / "files" / F1
    folder.mkdir(parents=True)
    (folder / "original.sav").write_bytes(b"$FL2" + b"\0" * 400)
    r = api.post(f"/real/{STUDY}/files/{F1}")
    assert r.status_code == 422 and "SPSS" in r.json()["detail"]
    assert api.get(f"/studies/r{STUDY}.{'0' * 16}/overview").status_code == 404


def test_same_definition_gives_the_same_key(api, one):
    again = save(api, approve(one[0]), [dict(wave="202611", file=F1)]).json()
    assert again["key"] == one[1]["key"]
    real._built.clear()
    assert api.get(f"/studies/{again['key']}/overview").json()["waves"][0]["cases"] == 100


def test_short_names_keep_whole_words():
    assert short_names(["Nota al local", "Nota al personal"]) == ["Local", "Personal"]
    assert short_names(["Igual", "Igual"]) == ["Igual", "Igual"]
