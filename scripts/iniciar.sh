#!/usr/bin/env bash
# Inicia la demostración con datos sintéticos; la aplicación inicia el motor. Ctrl+C detiene ambos.
# Para casos reales defina ConnectionStrings__Platform y Storage__Root, y use: ./scripts/iniciar.sh real
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --project engine
perfil='Demostración'
[ "${1:-}" = real ] && perfil='Casos reales (este equipo)'
dotnet run --project src/Platform.Web --launch-profile "$perfil"
