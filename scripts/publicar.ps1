# Publica la aplicación en este servidor Windows. Ejecútelo en el mismo servidor: el entorno de Python no se puede copiar entre equipos.
#   .\scripts\publicar.ps1 -Destino C:\Apps\ProcesamientoDeDatos -Datos D:\ProcesamientoDeDatos -Servidor SQLPROD01
# Repítalo para actualizar: detenga antes el sitio. Nunca cambia la carpeta de datos ni un appsettings.Production.json existente.
param(
    [Parameter(Mandatory)][string]$Destino,
    [Parameter(Mandatory)][string]$Datos,
    [Parameter(Mandatory)][string]$Servidor,
    [string]$Base = 'ProcesamientoDeDatos'
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
foreach ($ruta in $Destino, $Datos) { if (-not [IO.Path]::IsPathRooted($ruta)) { throw "Use una ruta completa: $ruta" } }
$web = Join-Path $Destino 'web'
$motor = Join-Path $Destino 'engine'
New-Item -ItemType Directory -Force $web, $motor, $Datos | Out-Null

dotnet publish src/Platform.Web -c Release -o $web
if ($LASTEXITCODE -ne 0) { throw 'No se pudo publicar la aplicación.' }

Copy-Item engine/pyproject.toml, engine/uv.lock $motor -Force
robocopy engine\src (Join-Path $motor 'src') /MIR /XD __pycache__ /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'No se pudo copiar el motor.' }
# Python queda junto a la aplicación: la cuenta del sitio no puede leer el perfil de quien publica.
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Destino 'python'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_LINK_MODE = 'copy'
if (-not $env:UV_SYSTEM_CERTS) { $env:UV_SYSTEM_CERTS = '1' }
uv sync --project $motor --locked --no-dev
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias del motor.' }

Copy-Item docs/sql/crear-base.sql $Destino -Force
$config = Join-Path $web 'appsettings.Production.json'
if (-not (Test-Path $config)) {
    $json = [ordered]@{
        ConnectionStrings = @{ Platform = "Server=$Servidor;Database=$Base;Integrated Security=true;Encrypt=true" }
        Storage = @{ Root = $Datos }
        Engine = [ordered]@{ Managed = $true; Command = (Join-Path $motor '.venv\Scripts\python.exe'); Arguments = '-m engine.cli' }
    } | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText($config, $json)
}
Write-Host "Publicado en $web. Siga con docs/produccion.md: base de datos, permisos y sitio."
