#!/usr/bin/env bash
# Inicia el motor de cálculo y la aplicación web con datos sintéticos. Ctrl+C detiene ambos.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --project engine
ENGINE_KEY="clave-solo-desarrollo" uv run --project engine engine serve --port 8765 &
motor=$!
trap 'kill "$motor" 2>/dev/null || true' EXIT
dotnet run --project src/Platform.Web
