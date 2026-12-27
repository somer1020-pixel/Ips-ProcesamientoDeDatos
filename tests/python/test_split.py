"""Un archivo que acumula varias olas se separa por una variable o por el mes de una fecha."""

import sys
from pathlib import Path

import polars as pl
import pytest
from engine.api.app import app
from engine.readers.spss import split
from engine.readers.spss import study as real
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parents[1] / "fixtures"))
import crear_sav  # noqa: E402

KEY = {"X-Engine-Key": "clave-de-prueba-larga"}
STUDY, FILE = "0123456789abcdef", "a" * 16
URL = f"/real/{STUDY}/files/{FILE}"


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE_KEY", KEY["X-Engine-Key"])
    monkeypatch.setenv("ENGINE_DATA", str(tmp_path))
    real._built.clear()
    real._structure.cache_clear()
    folder = tmp_path / "studies" / STUDY / "files" / FILE
    folder.mkdir(parents=True)
    crear_sav.accumulated(folder / "original.sav")
    client = TestClient(app, headers=KEY, raise_server_exceptions=False)
    client.read = client.post(URL).json()
    return client


def save(api, waves):
    mapped = [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"], missing=[float(x) for x in v["suspects"]]) for v in api.read["variables"] if not v["personal"]]
    return api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave=w, file=FILE, select=s) for w, s in waves], variables=mapped))


def test_por_variable_de_texto(api):
    p = api.post(f"{URL}/split", json={}).json()
    assert (p["variable"], p["without"], p["by_value"][0]["suggested"]) == ("OLA", 1, True)
    assert [(g["wave"], g["cases"], g["first"], g["last"], g["guessed"]) for g in p["groups"]] == [
        ("202608", 299, "2026-08", "2026-08", False), ("202609", 300, "2026-09", "2026-10", False), ("202610", 300, "2026-10", "2026-10", False)]
    names = {v["name"] for v in p["by_value"] + p["by_date"]}
    assert not names & {"NOMBRE_CLIENTE", "FONO"}

    saved = save(api, [(g["wave"], dict(variable="OLA", date=False, values=[g["value"]])) for g in p["groups"]]).json()
    assert [w["cases"] for w in saved["waves"]] == [299, 300, 300]
    waves = ["202608", "202609", "202610"]
    cards = {w: api.post("/cex", json=dict(study=saved["key"], waves=waves, wave=w)).json()["cards"] for w in waves}
    assert (cards["202608"]["csat"]["n"], cards["202608"]["nps"]["n"]) == (0, 270)
    assert cards["202609"]["csat"]["top"] == pytest.approx(100 * 60 / 95) and cards["202609"]["nps"]["net"] == pytest.approx(100 * 20 / 90)
    checks = {w: {c["name"]: c for c in api.get(f"/studies/{saved['key']}/validation/{w}").json()["checks"]} for w in waves}
    assert checks["202609"]["Fechas fuera de la ola"]["result"].startswith("5 ")
    # Una pregunta que no se hizo en agosto aparece vacía solo en agosto.
    assert "P1" in checks["202608"]["Variables vacías"]["result"] and "P1" not in checks["202609"]["Variables vacías"]["result"]


@pytest.mark.parametrize("variable, cases", [("FECHA", [300, 295, 305]), ("VISITA", [300, 300, 300])])
def test_por_fecha_aunque_este_escrita_como_texto(api, variable, cases):
    p = api.post(f"{URL}/split", json=dict(variable=variable, date=True)).json()
    assert {v["name"] for v in p["by_date"]} == {"FECHA", "VISITA"}
    assert [(g["wave"], g["cases"]) for g in p["groups"]] == list(zip(["202608", "202609", "202610"], cases))
    saved = save(api, [(g["wave"], dict(variable=variable, date=True, first=g["first"], last=g["last"])) for g in p["groups"]]).json()
    assert [w["cases"] for w in saved["waves"]] == cases


def test_fecha_de_inicio_y_de_termino(api):
    ask = lambda **q: api.post(f"{URL}/split", json=dict(variable="FECHA", date=True, **q)).json()  # noqa: E731
    whole = ask()
    assert (whole["low"], whole["high"], whole["outside"]) == ("2026-08-01", "2026-10-28", 0)
    assert [(g["first"], g["last"]) for g in whole["groups"]] == [("2026-08-01", "2026-08-31"), ("2026-09-01", "2026-09-30"), ("2026-10-01", "2026-10-31")]
    # A mano: 300 casos en 28 días; los días 1 a 20 tienen 11 casos y los días 21 a 28, 10.
    one = ask(first="2026-08-15", last="2026-08-20", single=True)
    assert [(g["cases"], g["wave"]) for g in one["groups"]] == [(66, "202608")] and one["outside"] == 900 - 66
    parts = ask(first="2026-08-15", last="2026-09-02")
    assert [(g["first"], g["last"], g["wave"]) for g in parts["groups"]] == [("2026-08-15", "2026-08-31", "202608"), ("2026-09-01", "2026-09-02", "202609")]
    ranges = [dict(first="2026-08-01", last="2026-08-20", wave="202608"), dict(first="2026-08-21", last="2026-09-30", wave=None)]
    assert [g["cases"] for g in ask(ranges=ranges)["groups"]] == [220, 80 + 295]

    saved = save(api, [("202608", dict(variable="FECHA", date=True, first="2026-08-15", last="2026-08-20"))]).json()
    assert saved["waves"][0]["cases"] == 66
    # Una ola que cruza de mes a propósito no se advierte.
    saved = save(api, [("202608", dict(variable="FECHA", date=True, first="2026-08-21", last="2026-09-05"))]).json()
    checks = {c["name"]: c["result"] for c in api.get(f"/studies/{saved['key']}/validation/202608").json()["checks"]}
    assert checks["Fechas fuera de la ola"] == "0 casos"
    assert "anterior o igual" in save(api, [("202608", dict(variable="FECHA", date=True, first="2026-09-05", last="2026-08-21"))]).text
    assert "sin casos" in save(api, [("202608", dict(variable="FECHA", date=True, first="2027-01-01", last="2027-01-31"))]).text


def test_registros_eliminados(api):
    select = dict(variable="OLA", date=False, values=["Medición Octubre 2026"])
    find = lambda **q: api.post(f"{URL}/records", json=dict(select=select, id="FOLIO", **q)).json()  # noqa: E731
    page = find(limit=2, columns=["P1", "COMENT"])
    assert (page["in_wave"], page["total"], [(r["row"], r["id"]) for r in page["rows"]]) == (300, 300, [(600, "10000"), (601, "10001")])
    assert page["rows"][0]["cells"] == ["Muy satisfecho", "Muy buena atención"]
    found = find(ids=["10005", "10005000", "8000"], every=True)
    assert (found["every"], found["unknown"]) == ([605], ["10005000", "8000"])
    empty = find(variable="P2", value="(vacío)", every=True, limit=0)
    assert (empty["total"], len(empty["every"]), empty["rows"]) == (30, 30, [])
    assert {v["value"]: v["cases"] for v in empty["values"]} == {"10": 120, "8": 90, "6": 60, "(vacío)": 30}
    assert "dato personal" in api.post(f"{URL}/records", json=dict(variable="FONO")).text

    # Sin los 60 detractores de octubre: NPS 100*120/210. Las otras olas no cambian.
    drop = find(variable="P2", value="6", every=True, limit=0)["every"]
    mapped = [dict(name=v["name"], alias=v["alias"], concept=v["concept"], low=v["low"], high=v["high"], missing=[float(x) for x in v["suspects"]]) for v in api.read["variables"] if not v["personal"]]
    september = dict(variable="OLA", date=False, values=["Medición septiembre 2026"])
    saved = api.post(f"/real/{STUDY}/versions", json=dict(waves=[dict(wave="202609", file=FILE, select=september, drop=drop), dict(wave="202610", file=FILE, select=select, drop=drop)], variables=mapped)).json()
    assert [w["cases"] for w in saved["waves"]] == [300, 240]
    card = api.post("/cex", json=dict(study=saved["key"], waves=["202609", "202610"], wave="202610")).json()["cards"]["nps"]
    assert (card["n"], card["net"]) == (210, pytest.approx(100 * 120 / 210))
    checks = {w: {c["name"]: c["result"] for c in api.get(f"/studies/{saved['key']}/validation/{w}").json()["checks"]} for w in ("202609", "202610")}
    assert checks["202610"]["Registros eliminados"].startswith("60 ") and "Registros eliminados" not in checks["202609"]
    assert find(drop=drop)["in_wave"] == 240 and len(api.post(f"{URL}/records", json=dict(only=drop[:3], id="FOLIO")).json()["rows"]) == 3
    assert api.post(f"{URL}/split", json=dict(drop=drop)).json()["groups"][-1]["cases"] == 240


def test_dos_valores_en_una_ola_y_errores_claros(api):
    both = dict(variable="OLA", date=False, values=["Medición AGOSTO 2026", "Medición septiembre 2026"])
    assert [w["cases"] for w in save(api, [("202609", both)]).json()["waves"]] == [599]
    assert "sin casos" in save(api, [("202609", dict(variable="OLA", date=False, values=["Otra"]))]).text
    assert "dato personal" in save(api, [("202609", dict(variable="FONO", date=False, values=["1"]))]).text
    assert api.post(f"{URL}/split", json=dict(variable="NOMBRE_CLIENTE")).status_code == 422
    assert "fechas" in save(api, [("202609", dict(variable="OLA", date=True, values=["2026-09"]))]).text


@pytest.mark.parametrize("text, month", [("MEDICIÓN JUNIO 2025", "202506"), ("Ola setiembre de 2025", "202509"), ("jun-25", "202506"), ("2025-06", "202506"), ("202506", "202506"),
                                         ("06/2025", "202506"), ("June 2025", "202506"), ("Ola 3", None), ("6", None), ("2025", None), ("Mayor 2025", None)])
def test_mes_escrito_en_un_valor(text, month):
    assert split.month_of(text) == month


def test_orden_de_dia_y_mes():
    months = lambda *x: split._dates(pl.Series(x)).str.slice(0, 7).to_list()  # noqa: E731
    assert months("03-04-2025", "05-04-2025") == ["2025-04", "2025-04"]
    assert months("04/13/2025", "04/03/2025") == ["2025-04", "2025-04"]
    assert months("20250430", "2025-05-01 10:33") == ["2025-04", "2025-05"]
    assert split._dates(pl.Series(["31-02-2025"])) is None
    assert split._dates(pl.Series(["hola", "03-04-2025"])) is None


def test_un_mes_sin_año_no_se_adivina():
    df = pl.DataFrame({"MES": [6.0] * 4 + [7.0] * 4, "FECHA": ["2025-06-01", "2025-06-02", "2026-06-01", "2026-06-02", *["2026-07-01"] * 4]})
    base = dict(personal=False, empty=False, low=None, options=[], label="")
    p = split.preview(df, [base | dict(name="MES", kind="num", distinct=2), base | dict(name="FECHA", kind="date", distinct=0)], split.PreviewRequest(variable="MES"))
    assert [(g["value"], g["wave"], g["guessed"]) for g in p["groups"]] == [("7", "202607", True), ("6", None, False)]


def test_variables_y_valores_de_la_base(api):
    whole = api.post(f"{URL}/variables", json={}).json()
    found = {v["name"]: v for v in whole["variables"]}
    assert whole["cases"] == 900 and found["OLA"]["answered"] == 899 and found["OLA"]["distinct"] == 3
    assert found["FONO"]["personal"] and found["FONO"]["answered"] == 0
    wave = api.post(f"{URL}/variables", json=dict(select=dict(variable="OLA", values=["Medición AGOSTO 2026"]), drop=[0])).json()
    assert wave["cases"] == 298 and next(v for v in wave["variables"] if v["name"] == "P1")["answered"] == 0
    # Una nota tiene promedio; un código de categoría, no.
    assert found["P2"]["mean"] is None or found["P2"]["low"] <= found["P2"]["mean"] <= found["P2"]["high"]
    assert found["D2"]["mean"] is None
    label, code = (api.post(f"{URL}/records", json=dict(columns=["D2"], limit=1, codes=c)).json()["rows"][0]["cells"][0] for c in (False, True))
    assert (label, code) == ("Norte", "1")
    # Un teléfono escrito en un comentario no sale ni como valor, y el valor tapado sirve para filtrar.
    values = api.post(f"{URL}/records", json=dict(variable="COMENT")).json()["values"]
    hidden = next(v for v in values if "[dato personal]" in v["value"])
    assert not any(ch.isdigit() for v in values for ch in v["value"])
    assert api.post(f"{URL}/records", json=dict(variable="COMENT", value=hidden["value"], limit=0)).json()["total"] == hidden["cases"]
