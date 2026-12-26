# Inicia la aplicación; ella inicia el motor de cálculo. Ctrl+C detiene ambos.
#   .\scripts\iniciar.ps1          casos reales, en este equipo
#   .\scripts\iniciar.ps1 -Demo    demostración con datos sintéticos
param([switch]$Demo)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
uv sync --project engine
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias del motor.' }
$perfil = if ($Demo) { 'Demostración' } else { 'Casos reales (este equipo)' }
dotnet run --project src/Platform.Web --launch-profile $perfil
