# ProcesamientoDeDatos

Aplicación web para procesar y analizar estudios de experiencia de clientes (CEX) y salud de marca (BHT): carga, mapeo, cambios entre olas, ponderación, codificación, tablas de banner, dashboards y entregables.

Funciona de dos maneras:

- **Casos reales:** estudios CEX desde SPSS, con SQL Server y cuentas individuales. Empieza vacía.
- **Demostración:** estudios CEX y BHT con datos sintéticos, en memoria.

> Nunca suba archivos de encuestas a este repositorio: es público. Cárguelos solo en la aplicación.

## Probar con casos reales en su equipo (Windows)

1. Instale [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python si falta. En Visual Studio Installer, compruebe el componente **SQL Server Express LocalDB** y el SDK de .NET 10.
2. Abra `ProcesamientoDeDatos.slnx` en Visual Studio y elija `Platform.Web` como proyecto de inicio.
3. En la lista junto al botón de iniciar, elija **Casos reales (este equipo)** y pulse F5. La primera vez el motor descarga sus componentes y puede tardar unos minutos.
4. Cree la cuenta de administración y configure el segundo factor con una aplicación de autenticación.
5. En Administración, cree un cliente. En Estudios, cree el estudio y cargue su primera ola `.sav` o `.zsav`.
6. En Mapeo, apruebe o corrija cada sugerencia. Cuando no queda ninguna pendiente, el dashboard, las tablas, los drivers y los entregables usan sus casos.

Los datos quedan en `%LOCALAPPDATA%\ProcesamientoDeDatos` y en la base LocalDB `ProcesamientoDeDatos` de su equipo.

Sin Visual Studio:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/iniciar.ps1
```

Para instalarla en un servidor siga [docs/produccion.md](docs/produccion.md). El script de la base es [docs/sql/crear-base.sql](docs/sql/crear-base.sql).

## Demostración

En Visual Studio, elija el perfil **Demostración**. En Windows sin Visual Studio:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/iniciar.ps1 -Demo
```

Linux o macOS:

```bash
./scripts/iniciar.sh
```

Abra http://localhost:5080. La contraseña es `Demo-2026` y el código de segundo factor, `202611`.

| Correo | Rol | Alcance |
|---|---|---|
| a.fuentes@demo.example | Administrador | Todos |
| c.rojas@demo.example | Procesamiento | Banco, Retail y Telco |
| l.perez@demo.example | Analista | Banco y Retail |
| m.soto@bancodemo.example | Cliente | Banco, solo lo publicado |
| j.vidal@telcodemo.example | Cliente | Telco, solo lo publicado |

En la demostración, las decisiones se guardan en memoria: al reiniciar la aplicación vuelven a su estado inicial.

## Organización

| Carpeta | Contenido |
|---|---|
| `src/Platform.Web` | ASP.NET Core MVC, Razor, HTMX y ECharts |
| `src/Platform.Domain`, `Platform.Contracts`, `Platform.Infrastructure` | Dominio, contratos, SQL Server, cuentas y conexión con el motor |
| `src/Platform.Jobs` | Ejecutor de trabajos largos |
| `src/Platform.DimensionsReader` | Lector MDD/DDF, lector falso y comparador de frecuencias |
| `engine` | Motor de cálculo en Python: única fuente de los indicadores |
| `tests` | Pruebas de Python, .NET y navegador |
| `docs/design` | Diseño, mockups y [README-handoff](docs/design/README-handoff.md) |

## Pruebas

```bash
cd engine && uv run pytest -q
```

```bash
dotnet test --solution ProcesamientoDeDatos.slnx
```

La prueba con casos reales necesita un SQL Server de pruebas. Crea una base con nombre aleatorio y la borra al terminar. Sin `PDD_SQL`, se omite:

```bash
PDD_SQL='Server=localhost;User Id=sa;Password=…;TrustServerCertificate=true' dotnet test --solution ProcesamientoDeDatos.slnx
```

Los recorridos en navegador necesitan la aplicación recién iniciada y el paquete `playwright`. El de casos reales, además, una base vacía:

```bash
node tests/e2e/recorrido.cjs
```

```bash
engine/.venv/bin/python tests/fixtures/crear_sav.py /tmp/olas && node tests/e2e/recorrido-real.cjs /tmp/olas
```

## Qué falta

- **Resultados de referencia:** los cálculos se probaron contra casos hechos a mano, no contra tablas de la empresa. Compare un estudio conocido antes de entregar resultados.
- **Casos reales de BHT y archivos MDD/DDF:** todavía solo en la demostración.
- **Trabajos en segundo plano:** la cola vive en memoria. Si la aplicación se reinicia, hay que pedir de nuevo el trabajo en curso. Los entregables ya generados se conservan.
- **Una sola instancia:** no admite varios servidores a la vez.
- **Salida SPSS:** pendiente de confirmar los términos de uso del módulo SPSS I/O.
- **Lealtad, riesgo de fuga y brand equity:** aparecen «Sin calcular» hasta tener las fórmulas de la empresa.
- **Conversión entre escalas:** si una pregunta cambia de escala, la serie se corta. No hay fórmula de conversión definida.
- **Retención y respaldos:** se configuran fuera de la aplicación, según lo que decida la empresa.

### Comprobar el lector de Dimensions

`DimensionsCaseReader` no se ha probado: necesita Windows x64 y una licencia de Dimensions. En ese equipo:

```powershell
dotnet run --project src/Platform.DimensionsReader -- leer --mdd estudio.mdd --ddf estudio.ddf --salida lectura
```

```powershell
dotnet run --project src/Platform.DimensionsReader -- comparar --referencia referencia.csv --lectura lectura
```
