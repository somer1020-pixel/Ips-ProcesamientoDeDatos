"""engine serve | engine run job.json. Salida: 0 correcto, 2 error de datos sin reintento, 1 error técnico con reintento."""

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from . import service
from .exporters import catalog


class DatasetRef(BaseModel):
    studyKey: str
    waves: list[str]
    dataVersion: int


class Job(BaseModel):
    jobId: str
    type: Literal["banner_tables"]
    dataset: DatasetRef
    mappingVersion: int
    weightVersion: str
    ruleSetVersion: int
    request: dict[str, Any]
    output: str


def emit(**event: Any) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def run(path: Path) -> int:
    temporary: Path | None = None
    try:
        job = Job.model_validate_json(path.read_text("utf-8"))
        request = service.TablesRequest.model_validate({**job.request, "study": job.dataset.studyKey, "waves": job.dataset.waves})
        output = Path(job.output)
        temporary = output.with_name(output.name + ".tmp")
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        result = service.banner_tables(request, lambda done, total: emit(type="progress", done=done, total=total))
        content = catalog.write_tables(result["tables"], request.wave)
        (temporary / "tablas.xlsx").write_bytes(content)
        (temporary / "result.json").write_text(json.dumps(result, ensure_ascii=False), "utf-8")
        output.mkdir(parents=True, exist_ok=True)
        for file in temporary.iterdir():
            os.replace(file, output / file.name)  # nunca hay un resultado a medias visible
        emit(type="result", path=str(output / "tablas.xlsx"), sha256=hashlib.sha256(content).hexdigest())
        return 0
    except (ValidationError, ValueError, LookupError) as e:
        emit(type="error", message=str(e))
        return 2
    except Exception as e:  # noqa: BLE001
        emit(type="error", message=f"{type(e).__name__}: {e}")
        return 1
    finally:
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(prog="engine")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run").add_argument("job", type=Path)
    commands.add_parser("serve").add_argument("--port", type=int, default=8765)
    commands.add_parser("schema")
    args = parser.parse_args()
    if args.command == "run":
        sys.exit(run(args.job))
    if args.command == "schema":
        print(json.dumps(Job.model_json_schema(), indent=2, ensure_ascii=False))
        return
    if not os.environ.get("ENGINE_KEY"):
        sys.exit("Falta la variable ENGINE_KEY.")
    import uvicorn

    uvicorn.run("engine.api.app:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
