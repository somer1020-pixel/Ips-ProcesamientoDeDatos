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
    p = api.get(f"{URL}/split").json()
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
    p = api.get(f"{URL}/split", params=dict(variable=variable, date=True)).json()
    assert {v["name"] for v in p["by_date"]} == {"FECHA", "VISITA"}
    assert [(g["wave"], g["cases"]) for g in p["groups"]] == list(zip(["202608", "202609", "202610"], cases))
    saved = save(api, [(g["wave"], dict(variable=variable, date=True, values=[g["value"]])) for g in p["groups"]]).json()
    assert [w["cases"] for w in saved["waves"]] == cases


def test_dos_valores_en_una_ola_y_errores_claros(api):
    both = dict(variable="OLA", date=False, values=["Medición AGOSTO 2026", "Medición septiembre 2026"])
    assert [w["cases"] for w in save(api, [("202609", both)]).json()["waves"]] == [599]
    assert "sin casos" in save(api, [("202609", dict(variable="OLA", date=False, values=["Otra"]))]).text
    assert "dato personal" in save(api, [("202609", dict(variable="FONO", date=False, values=["1"]))]).text
    assert api.get(f"{URL}/split", params=dict(variable="NOMBRE_CLIENTE")).status_code == 422
    assert "fechas" in save(api, [("202609", dict(variable="OLA", date=True, values=["2026-09"]))]).text


@pytest.mark.parametrize("text, month", [("MEDICIÓN JUNIO 2025", "202506"), ("Ola setiembre de 2025", "202509"), ("jun-25", "202506"), ("2025-06", "202506"), ("202506", "202506"),
                                         ("06/2025", "202506"), ("June 2025", "202506"), ("Ola 3", None), ("6", None), ("2025", None), ("Mayor 2025", None)])
def test_mes_escrito_en_un_valor(text, month):
    assert split.month_of(text) == month


def test_orden_de_dia_y_mes():
    months = lambda *x: split._months(pl.Series(x)).to_list()  # noqa: E731
    assert months("03-04-2025", "05-04-2025") == ["2025-04", "2025-04"]
    assert months("04/13/2025", "04/03/2025") == ["2025-04", "2025-04"]
    assert months("20250430", "2025-05-01 10:33") == ["2025-04", "2025-05"]
    assert split._months(pl.Series(["hola", "03-04-2025"])) is None


def test_un_mes_sin_año_no_se_adivina():
    df = pl.DataFrame({"MES": [6.0] * 4 + [7.0] * 4, "FECHA": ["2025-06-01", "2025-06-02", "2026-06-01", "2026-06-02", *["2026-07-01"] * 4]})
    base = dict(personal=False, empty=False, low=None, options=[], label="")
    p = split.preview(df, [base | dict(name="MES", kind="num", distinct=2), base | dict(name="FECHA", kind="date", distinct=0)], "MES", False)
    assert [(g["value"], g["wave"], g["guessed"]) for g in p["groups"]] == [("7", "202607", True), ("6", None, False)]
