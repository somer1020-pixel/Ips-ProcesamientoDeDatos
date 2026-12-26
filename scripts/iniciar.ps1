# Inicia el motor de cálculo y la aplicación web con datos sintéticos. Ctrl+C detiene ambos.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
uv sync --project engine
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias del motor.' }
$env:ENGINE_KEY = 'clave-solo-desarrollo'
$motor = Start-Process uv -ArgumentList 'run', '--project', 'engine', 'engine', 'serve', '--port', '8765' -PassThru -NoNewWindow
try { dotnet run --project src/Platform.Web }
finally { taskkill /PID $motor.Id /T /F | Out-Null }
