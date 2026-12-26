"""Contratos del motor: API, línea de comandos, supresión, salidas y límites entre módulos."""

import ast
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pytest
from fastapi.testclient import TestClient

import engine
from engine import service
from engine.api.app import app
from engine.exporters import catalog
from engine.techniques import weighting

KEY = {"X-Engine-Key": "clave-de-prueba-larga"}
SOURCE = Path(engine.__file__).parent


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("ENGINE_KEY", KEY["X-Engine-Key"])


@pytest.fixture
def api():
    return TestClient(app, raise_server_exceptions=False)


def waves(study: str) -> list[str]:
    return service.dataset(study).waves


def query(study: str = "banco", **extra) -> dict:
    w = waves(study)
    return dict(study=study, waves=w, wave=w[-2]) | extra


def plan(study: str = "banco", **extra) -> dict:
    return query(study, questions=["P1"], banners=["sex", "channel"] if study == "banco" else ["sex"]) | extra


@pytest.mark.parametrize("headers", [{}, {"X-Engine-Key": "otra"}, {"X-Engine-Key": "ñ".encode()}])
def test_api_rejects_without_key(api, headers):
    assert api.get("/health", headers=headers).status_code == 401
    assert api.post("/cex", json=query(), headers=headers).status_code == 401


def test_api_errors_are_clear(api):
    assert api.get("/studies/otro/overview", headers=KEY).status_code == 404
    assert api.post("/cex", json=query() | {"wave": "190001"}, headers=KEY).status_code == 404
    assert api.post("/bht", json=query(), headers=KEY).status_code == 422
    assert api.post("/tables", json=plan() | {"questions": ["NO"]}, headers=KEY).status_code == 422
    assert api.post("/exports/otro", json=plan(), headers=KEY).status_code == 404


def test_unauthorized_wave_never_enters(api):
    w = waves("banco")
    r = api.post("/cex", json=dict(study="banco", waves=w[:3], wave=w[2], period="m12"), headers=KEY).json()
    assert r["waves"] == w[:3] and [t["wave"] for t in r["trend"]] == w[:3]
    assert api.post("/cex", json=dict(study="banco", waves=w[:3], wave=w[5]), headers=KEY).status_code == 404


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


@pytest.mark.parametrize("path,body", [
    ("/cex", dict(filters={"channel": "App"})), ("/drivers", {}), ("/bht", dict(study="retail", filters={"zone": "Sur", "age": "18 a 34", "sex": "Hombre"})),
    ("/tables", dict(questions=["P1", "P2", "P3"], banners=["sex", "channel"])),
])
def test_suppressed_results_carry_no_value(api, path, body):
    r = api.post(path, json=query(body.get("study", "banco")) | body, headers=KEY)
    assert r.status_code == 200
    hidden = [d for d in walk(r.json()) if d.get("suppressed")]
    if path != "/drivers":
        assert hidden
    allowed = {"n", "suppressed", "low_base", "delta", "name", "brand", "asked", "size", "attribution", "value", "marks", "trend",
               "group", "label", "letter", "weighted", "effective"}  # las bases sí se muestran
    for d in hidden:
        assert set(d) <= allowed and d.get("value") is None and d.get("delta") is None and not d.get("marks") and not d.get("trend")


def test_brand_not_asked_is_missing_in_trend():
    q = service.Query(**query("retail"))
    values = {t["brand"]: t["values"] for t in service.bht_dashboard(q)["trend"]}
    assert None in values["Marca C"] and 0 not in values["Marca C"]


def test_rim_reports_problems():
    a = np.array(["x"] * 95 + ["y"] * 5)
    assert not weighting.rim({"a": a}, {"a": {"x": 20, "y": 80}}).converged
    for goal, text in [({"x": 50, "y": 40}, "100%"), ({"x": 50, "z": 50}, "sin meta|no tiene casos"), ({"x": 100}, "sin meta")]:
        with pytest.raises(weighting.WeightingError, match=text):
            weighting.rim({"a": a}, {"a": goal})


def test_non_converging_weight_blocks_calculation(api):
    w = waves("banco")[-2]
    choice = dict(method="rim", rules=dict(weight_min=0.99, weight_max=1.01))
    assert api.post("/cex", json=query(weights={w: choice}), headers=KEY).status_code == 422


def test_weight_choice_changes_result(api):
    w = waves("banco")[-2]
    rim = api.post("/cex", json=query(), headers=KEY).json()["cards"]["nps"]["net"]
    cell = api.post("/cex", json=query(weights={w: dict(method="cells")}), headers=KEY).json()["cards"]["nps"]["net"]
    assert rim != cell


def files(study: str) -> dict[str, bytes]:
    req = service.TablesRequest(**plan(study, questions=["P1", "P2", "P3"]))
    return {k: catalog.EXPORTERS[k][0](req) for k in catalog.EXPORTERS}


def test_exports_agree_and_hide_personal_data():
    made = files("banco")
    rows = catalog.consistency({k: v for k, v in made.items() if k != "excel_client"}, service.Query(**query()))
    assert rows and all(r["match"] for r in rows)
    text = []
    for k in ("excel_client", "excel_tables"):
        for sheet in openpyxl.load_workbook(io.BytesIO(made[k]), read_only=True):
            text += [str(c) for row in sheet.iter_rows(values_only=True) for c in row if c is not None]
    assert not [t for t in text if t in ("NOMBRE", "TELEFONO", "EMAIL") or "@" in t]


def test_offline_html_is_self_contained():
    html = catalog.html_offline(service.Query(**query()))
    assert b"http://" not in html.replace(b"http://www.w3.org/", b"") and b"https://" not in html and b"<script src" not in html


def test_altered_output_is_detected():
    q = service.Query(**query())
    other = service.Query(**query() | {"wave": waves("banco")[-3]})
    made = {"html": catalog.html_offline(q), "pptx": catalog.powerpoint(other)}
    assert any(not r["match"] for r in catalog.consistency(made, q))


def test_coding_round_trip():
    groups = service.open_text("banco", waves("banco")[-1], "similar")["groups"][:3]
    book = catalog.coding_export([dict(id=g["id"], texts=g["texts"], cases=g["cases"], codes=[110]) for g in groups], 1)
    ids = {g["id"] for g in groups}
    r = catalog.coding_import(book, ids, {110}, 1)
    assert json.dumps(r).count("110") >= 3
    with pytest.raises(ValueError):
        catalog.coding_import(b"no es un excel", ids, {110}, 1)
    assert "110" not in json.dumps(catalog.coding_import(book, ids, {210}, 1).get("codes", {}))


def job(tmp_path: Path, **extra) -> Path:
    w = waves("banco")
    body = dict(jobId="prueba", type="banner_tables", dataset=dict(studyKey="banco", waves=w, dataVersion=1), mappingVersion=1,
                weightVersion="rim_v1", ruleSetVersion=1, request=dict(wave=w[-2], questions=["P1", "P2"], banners=["sex"]), output=str(tmp_path / "salida")) | extra
    path = tmp_path / "job.json"
    path.write_text(json.dumps(body), "utf-8")
    return path


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "engine.cli", *args], capture_output=True, text=True, encoding="utf-8", timeout=60)


def test_cli_success(tmp_path):
    r = cli("run", str(job(tmp_path)))
    events = [json.loads(line) for line in r.stdout.splitlines()]
    assert r.returncode == 0, r.stderr
    assert [e["type"] for e in events] == ["progress", "progress", "result"]
    assert (tmp_path / "salida" / "tablas.xlsx").exists() and not (tmp_path / "salida.tmp").exists()


def test_cli_data_error_is_not_retryable(tmp_path):
    r = cli("run", str(job(tmp_path, request=dict(wave="190001", questions=["P1"]))))
    assert r.returncode == 2 and json.loads(r.stdout.splitlines()[-1])["type"] == "error" and not (tmp_path / "salida").exists()


def test_cli_technical_error_is_retryable(tmp_path):
    (tmp_path / "archivo").write_text("x")
    r = cli("run", str(job(tmp_path, output=str(tmp_path / "archivo" / "dentro"))))
    assert r.returncode == 1 and json.loads(r.stdout.splitlines()[-1])["type"] == "error"


@pytest.mark.parametrize("module,other", [("cex", "bht"), ("bht", "cex")])
def test_modules_do_not_import_each_other(module, other):
    for file in (SOURCE / "modules" / module).rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                assert other not in ast.unparse(node), f"{file} importa {other}"
