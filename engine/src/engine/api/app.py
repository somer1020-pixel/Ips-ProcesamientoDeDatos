"""API de consultas rápidas. Escucha solo en 127.0.0.1 y exige una clave interna."""

import base64
import hmac
import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from .. import __version__, service
from ..exporters import catalog
from ..process import service as process
from ..readers.spss import records, split
from ..readers.spss import study as real
from ..techniques.weighting import WeightingError


def require_key(x_engine_key: str = Header("")) -> None:
    expected = os.environ.get("ENGINE_KEY", "")
    if not expected or not hmac.compare_digest(x_engine_key.encode(), expected.encode()):
        raise HTTPException(401, "Clave interna no válida.")


app = FastAPI(title="Motor de ProcesamientoDeDatos", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(require_key)])


@app.exception_handler(service.NotFound)
def not_found(_: Request, e: service.NotFound) -> JSONResponse:
    return JSONResponse({"detail": str(e)}, 404)


@app.exception_handler(ValueError)
def bad_data(_: Request, e: ValueError) -> JSONResponse:
    return JSONResponse({"detail": str(e)}, 422)


app.add_exception_handler(WeightingError, bad_data)  # type: ignore[arg-type]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/studies/{study}/overview")
def overview(study: str) -> dict[str, Any]:
    return service.overview(study)


@app.get("/studies/{study}/validation/{wave}")
def validation(study: str, wave: str, duplicates_resolved: bool = False) -> dict[str, Any]:
    return service.validation(study, wave, duplicates_resolved)


@app.get("/studies/{study}/variables")
def variables(study: str) -> dict[str, Any]:
    return service.variable_list(study)


@app.get("/studies/{study}/wave-changes")
def wave_changes(study: str) -> dict[str, Any]:
    return service.wave_changes(study)


@app.get("/studies/{study}/scale-series")
def scale_series(study: str, joined: bool = False) -> dict[str, Any]:
    return service.scale_series(study, joined)


@app.get("/studies/{study}/questions")
def questions(study: str) -> dict[str, Any]:
    return service.question_catalog(study)


@app.get("/studies/{study}/open-text/{wave}")
def open_text(study: str, wave: str, mode: str = "similar") -> dict[str, Any]:
    return service.open_text(study, wave, mode)


@app.get("/studies/{study}/weight-options/{wave}")
def weight_options(study: str, wave: str, waves: str = "") -> dict[str, Any]:
    """`waves`: las olas de un periodo, separadas por comas."""
    return service.weight_options(study, waves.split(",") if waves else [wave])


@app.post("/real/{study}/files/{file}")
def import_file(study: str, file: str) -> dict[str, Any]:
    return real.import_file(study, file)


@app.post("/real/{study}/files/{file}/split")
def split_preview(study: str, file: str, q: split.PreviewRequest) -> dict[str, Any]:
    return real.split_preview(study, file, q)


@app.post("/real/{study}/files/{file}/records")
def find_records(study: str, file: str, q: records.RecordsRequest) -> dict[str, Any]:
    return real.find_records(study, file, q)


@app.post("/real/{study}/files/{file}/variables")
def describe(study: str, file: str, q: records.Scope) -> dict[str, Any]:
    return real.describe(study, file, q)


@app.delete("/real/{study}/files/{file}")
def delete_file(study: str, file: str) -> dict[str, str]:
    real.delete_file(study, file)
    return {"status": "ok"}


@app.post("/real/{study}/versions")
def save_version(study: str, definition: real.Definition) -> dict[str, Any]:
    return real.save(study, definition)


@app.post("/weighting")
def weighting(req: service.WeightingRequest) -> dict[str, Any]:
    return service.weight(req)


@app.post("/tables")
def tables(req: service.TablesRequest) -> dict[str, Any]:
    return service.banner_tables(req)


@app.post("/cex")
def cex(q: service.Query) -> dict[str, Any]:
    return service.cex_dashboard(q)


@app.post("/bht")
def bht(q: service.Query) -> dict[str, Any]:
    return service.bht_dashboard(q)


@app.post("/drivers")
def drivers(q: service.DriversRequest) -> dict[str, Any]:
    return service.driver_analysis(q)


@app.post("/exports/{kind}")
def export(kind: str, req: service.TablesRequest) -> Response:
    if kind not in catalog.EXPORTERS:
        raise HTTPException(404, "Ese formato no existe.")
    build, media, _ = catalog.EXPORTERS[kind]
    return Response(build(req), media_type=media)


class ConsistencyRequest(BaseModel):
    query: service.Query
    files: dict[str, str]


@app.post("/consistency")
def consistency(req: ConsistencyRequest) -> list[dict[str, Any]]:
    return catalog.consistency({k: base64.b64decode(v) for k, v in req.files.items()}, req.query)


class CodingRow(BaseModel):
    id: str
    texts: list[str]
    cases: int
    codes: list[int]


class CodingExport(BaseModel):
    version: int
    rows: list[CodingRow]


class CodingImport(BaseModel):
    content: str
    groups: set[str]
    codes: set[int]
    version: int


@app.post("/coding/export")
def coding_export(req: CodingExport) -> Response:
    return Response(catalog.coding_export([r.model_dump() for r in req.rows], req.version), media_type=catalog.XLSX)


@app.post("/coding/import")
def coding_import(req: CodingImport) -> dict[str, Any]:
    return catalog.coding_import(base64.b64decode(req.content), req.groups, req.codes, req.version)


class FileContent(BaseModel):
    content: str


@app.get("/studies/{study}/process-catalog")
def process_catalog(study: str) -> dict[str, Any]:
    return process.catalog(study)


@app.post("/studies/{study}/process-form")
def process_form(study: str, req: FileContent) -> dict[str, Any]:
    return process.form(study, base64.b64decode(req.content))


@app.post("/studies/{study}/process-themes")
def process_themes(study: str, req: FileContent) -> dict[str, Any]:
    return process.themes(study, base64.b64decode(req.content))


@app.post("/process")
def run_process(req: process.ProcessRequest) -> dict[str, Any]:
    return dict(tables=process.run(req))


@app.post("/process/{kind}")
def process_file(kind: str, req: process.ProcessRequest) -> Response:
    if kind not in ("excel", "coded"):
        raise HTTPException(404, "Ese formato no existe.")
    return Response(process.workbook(req) if kind == "excel" else process.coded(req), media_type=catalog.XLSX)
