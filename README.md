# ProcesamientoDeDatos

Aplicación web para procesar y analizar estudios de experiencia de clientes (CEX) y salud de marca (BHT): carga, mapeo, cambios entre olas, ponderación, codificación, tablas de banner, dashboards y entregables.

> **Versión de demostración.** Solo usa datos sintéticos generados por el motor. No cargue datos reales.

## Iniciar

Requisitos: [.NET SDK 10](https://dotnet.microsoft.com/download), [uv](https://docs.astral.sh/uv/) (instala Python si falta).

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/iniciar.ps1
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

Las decisiones se guardan en memoria: al reiniciar la aplicación vuelven a su estado inicial.

## Organización

| Carpeta | Contenido |
|---|---|
| `src/Platform.Web` | ASP.NET Core MVC, Razor, HTMX y ECharts |
| `src/Platform.Domain`, `Platform.Contracts`, `Platform.Infrastructure` | Dominio, contratos y conexión con el motor |
| `src/Platform.Jobs` | Ejecutor de trabajos largos; recibirá Hangfire |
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

El recorrido en navegador necesita la aplicación recién iniciada y el paquete `playwright`:

```bash
node tests/e2e/recorrido.cjs
```

## Qué falta

- **Persistencia y acceso definitivos:** SQL Server, ASP.NET Core Identity con segundo factor por persona y Hangfire. Hoy hay almacén y cola en memoria, y un acceso común de demostración.
- **Lectura de archivos reales:** un `.sav` o un par MDD/DDF cargado se valida y se registra, pero no entra al cálculo.
- **Salida SPSS:** pendiente de confirmar los términos de uso del módulo SPSS I/O.
- **Lealtad, riesgo de fuga y brand equity:** aparecen «Sin calcular» hasta tener las fórmulas de la empresa.
- **Publicación de estudios BHT:** bloqueada hasta comparar sus salidas (fase 6).
- **Resultados de referencia:** los cálculos se probaron contra casos hechos a mano, no contra tablas de la empresa.

### Comprobar el lector de Dimensions

`DimensionsCaseReader` no se ha probado: necesita Windows x64 y una licencia de Dimensions. En ese equipo:

```powershell
dotnet run --project src/Platform.DimensionsReader -- leer --mdd estudio.mdd --ddf estudio.ddf --salida lectura
```

```powershell
dotnet run --project src/Platform.DimensionsReader -- comparar --referencia referencia.csv --lectura lectura
```
