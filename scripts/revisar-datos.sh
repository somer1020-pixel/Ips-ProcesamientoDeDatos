#!/usr/bin/env bash
# Falla si hay archivos de datos o de Office versionados fuera de tests/fixtures/synthetic/.
set -euo pipefail
encontrados=$(git ls-files | grep -iE '\.(sav|zsav|mdd|ddf|dzf|parquet|xlsx|pptx)$' | grep -v '^tests/fixtures/synthetic/' || true)
if [ -n "$encontrados" ]; then
  printf 'No se permiten archivos de datos en el repositorio:\n%s\n' "$encontrados"
  exit 1
fi
echo 'Sin archivos de datos.'
