# ProcesamientoDeDatos

Aplicación web para procesar y analizar estudios de experiencia de clientes (CEX) y salud de marca (BHT): carga, mapeo, cambios entre olas, ponderación, codificación, tablas de banner, dashboards y entregables.

Funciona de dos maneras:

- **Casos reales:** estudios CEX desde SPSS o desde MDD + DDF de Dimensions, con SQL Server y cuentas individuales. Empieza vacía.
- **Demostración:** estudios CEX y BHT con datos sintéticos, en memoria.

> Nunca suba archivos de encuestas a este repositorio: es público. Cárguelos solo en la aplicación.

## Probar con casos reales en su equipo (Windows)

1. Instale [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python si falta. En Visual Studio Installer, compruebe el componente **SQL Server Express LocalDB** y el SDK de .NET 10.
2. Abra `ProcesamientoDeDatos.slnx` en Visual Studio y elija `Platform.Web` como proyecto de inicio.
3. En la lista junto al botón de iniciar, elija **Casos reales (este equipo)** y pulse F5. La primera vez el motor descarga sus componentes y puede tardar unos minutos.
4. Cree la cuenta de administración y configure el segundo factor con una aplicación de autenticación.
5. En Administración, cree un cliente. En Estudios, cree el estudio y cargue su primera ola: un `.sav` o `.zsav`, o el `.mdd` y el `.ddf` juntos.
6. En Mapeo, apruebe o corrija cada sugerencia. Cuando no queda ninguna pendiente, el dashboard, las tablas, los drivers y los entregables usan sus casos.

Para un trimestre fijo o móvil, o el acumulado del año, use el selector «Periodo». Las encuestas de sus olas se calculan como una sola base. En Ponderación, el mismo selector permite darle su propio peso.

Para entregar tablas con la forma del equipo de procesamiento, use **Procesos**: suba la ficha comercial en Excel, revise los procesos que propone, importe los temas de las preguntas codificadas desde un proceso anterior y descargue el Excel.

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
| `src/Platform.DimensionsReader` | Lector MDD/DDF con Dimensions instalado, lector falso y comparador de frecuencias. La aplicación no lo usa |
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
engine/.venv/bin/python tests/fixtures/crear_sav.py /tmp/olas && engine/.venv/bin/python tests/fixtures/crear_dimensions.py /tmp/olas && engine/.venv/bin/python tests/fixtures/crear_ficha.py /tmp/olas && node tests/e2e/recorrido-real.cjs /tmp/olas
```

## Qué falta

- **Resultados de referencia:** los procesos coinciden con los de un estudio real. Ponderación, significancia, drivers y dashboards se probaron solo contra casos hechos a mano. Compare un estudio conocido antes de entregar resultados.
- **Archivos MDD/DDF:** el lector se comprobó con dos estudios reales, uno con loops. Compare las frecuencias del primer estudio con las de Dimensions antes de publicarlo.
- **Archivos .dzf:** se leen si son un ZIP con el `.ddf` dentro, que es lo que sugiere la documentación. Falta comprobarlo con uno generado por Dimensions.
- **Casos reales de BHT:** todavía solo en la demostración.
- **Trabajos en segundo plano:** la cola vive en memoria. Si la aplicación se reinicia, hay que pedir de nuevo el trabajo en curso. Los entregables ya generados se conservan.
- **Una sola instancia:** no admite varios servidores a la vez.
- **Salida SPSS:** se comprobó leyendo el archivo generado, no con SPSS Statistics. Abra el primero en SPSS y revise tildes, fechas y etiquetas.
- **Lealtad, riesgo de fuga y brand equity:** aparecen «Sin calcular» hasta tener las fórmulas de la empresa.
- **Conversión entre escalas:** si una pregunta cambia de escala, la serie se corta. No hay fórmula de conversión definida.
- **Retención y respaldos:** se configuran fuera de la aplicación, según lo que decida la empresa.

### Cómo se lee un MDD + DDF

La aplicación lee los dos archivos directamente; no necesita Dimensions ni licencia.

- Cada iteración de una grilla o loop es una variable: `P4[{espera}].nota`.
- Cada categoría de una pregunta múltiple es una variable No/Sí: `P6{cuenta}`.
- Si un archivo trae varias olas, o no se escribe el mes, queda en espera y el estudio no cambia. Se elige qué ola procesar, por los valores de una variable o por una fecha de inicio y de término. Esa ola se suma al histórico y el resto del archivo no se usa.
- El archivo se guarda una sola vez y más adelante se puede procesar otra ola suya. Las olas del histórico se conservan, salvo que se marque «Reemplazar».
- «Base de datos» muestra los registros de una ola o del archivo completo, y los valores de cada variable. Es solo consulta. La usan Administrador, Procesamiento y Analista.
- Ninguna variable se protege sola. En «Autorización de datos», Procesamiento elige la pregunta de autorización, qué respuestas significan «no autoriza» y qué variables se ocultan. Se ocultan solo en esos registros: en la base cliente, la base SPSS, las abiertas codificadas, los comentarios y «Base de datos». Las tablas y los indicadores no cambian. Sin una regla, todo sale de todos los registros y Entregables lo avisa.
- «Eliminar registros» saca encuestas de todos los cálculos y salidas. Exige una justificación y guarda quién y cuándo. El archivo original no cambia, la lista se descarga y los registros se pueden restaurar. Lo usan Administrador, Procesamiento y Analista.
- Si una versión nueva lee mejor los archivos, Mapeo y Carga muestran «Volver a leer el archivo». Usa el original guardado: no hay que subirlo otra vez.
- El código de una categoría sale del número escrito en su etiqueta, su nombre, su propiedad de valor o su factor. Se reconocen formas como `10`, `10.- Muy probable`, `Nota 10`, `Diez_10` o `Diez`, si juntas forman una escala seguida. Una opción sin número entre las notas queda con un código especial por confirmar. Si no hay números, la variable queda como texto. Revise las escalas en Mapeo.
- No hay tope de 2000 columnas por tabla. Una tabla más ancha se lee con `engine/readers/dimensions/database.py`, porque el SQLite de Python no la abre.
- Las entrevistas incompletas o de prueba entran al cálculo, con una advertencia en Carga y validación.

### Comparar con Dimensions instalado

`Platform.DimensionsReader` lee con los componentes de Dimensions y sirve para contrastar. No se ha probado: necesita Windows x64 y una licencia. En ese equipo:

```powershell
dotnet run --project src/Platform.DimensionsReader -- leer --mdd estudio.mdd --ddf estudio.ddf --salida lectura
```

```powershell
dotnet run --project src/Platform.DimensionsReader -- comparar --referencia referencia.csv --lectura lectura
```
