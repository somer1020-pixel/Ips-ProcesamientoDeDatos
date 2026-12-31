# README-handoff · Plataforma CEX y BHT

Documento de traspaso del diseño a Claude Code Web. Describe qué hace cada pantalla, qué lógica la respalda y qué falta decidir.

| | |
|---|---|
| Versión del handoff | 3.0.0 |
| Fecha | 27-12-2026 |
| Diseño | Lienzo «Plataforma CEX y BHT»: https://claude.ai/artifact/Nmq2kbXvnTwf1uebTQdPWk |
| Estado | Fase 0. Diseño propuesto, pendiente de aprobación |
| Idioma | Interfaz, mensajes y entregables en español. Código en inglés |

## 1. Cómo usar este documento

Orden de prioridad si hay contradicciones:

1. Lo que apruebe el equipo en una revisión posterior.
2. La especificación original del proyecto (secciones 1 a 16) y la tabla de stack.
3. Este documento.
4. Los mockups.

Reglas para quien implemente:

- Trabaja una fase a la vez (sección 14). Al terminar, muestra qué funciona, el resultado de las pruebas y qué falta. Espera aprobación.
- No inventes fórmulas. Si una regla figura como «Por confirmar» en la sección 7, debe quedar configurable y con ese estado visible.
- No des un cálculo por correcto sin compararlo con un resultado de referencia.
- **Las cifras de los mockups son sintéticas.** Sirven para ver el diseño. No son resultados de referencia ni se copian al código o a las pruebas.
- Cada pantalla muestra un momento distinto del proceso. Por ejemplo, 02 muestra la ola con un error que bloquea y 11 muestra la misma ola ya calculada.
- No subas bases reales al repositorio. Agrega a `.gitignore`: `*.sav`, `*.zsav`, `*.mdd`, `*.ddf`, `*.dzf`, `*.parquet`, `*.xlsx`, `*.pptx`. Un control en CI debe rechazar esos archivos salvo en `tests/fixtures/synthetic/`.

### Ubicación en el repositorio

```
docs/design/README-handoff.md      este archivo
docs/design/mockups/*.dc.html      un archivo por pantalla
docs/design/mockups/estilos.css    tokens y clases, origen de site.css
docs/design/mockups/menu.css       menú lateral
```

Los `.dc.html` son HTML con marcas propias del lienzo: `<dc-import>` equivale a una vista parcial, `<sc-for>` a un `foreach`, `<sc-if>` a un `if` y `{{campo}}` a un valor del modelo. Son referencia de estructura, textos y estados. No se copian como código de producción.

## 2. Stack definitivo y cambio frente a la sección 4

La tabla de stack reemplaza la arquitectura de la sección 4 de la especificación.

| Sección 4 | Stack elegido | Consecuencia |
|---|---|---|
| FastAPI como servidor de aplicación | ASP.NET Core MVC + Razor | FastAPI queda solo en localhost, como puerta al motor |
| React con TypeScript | HTMX + Bootstrap | Sin compilación de JavaScript. Tabulator y ECharts se inician desde atributos `data-*` |
| PostgreSQL | SQL Server 2025 | Metadatos, usuarios, configuración, auditoría y cola |
| Cola sin definir | Hangfire con SQL Server | Reintentos y cancelación |
| Polars o DuckDB | Polars | Una sola librería de cálculo |
| `readers/dimensions` en Python | Servicio Windows en C# | Sale de la librería Python |

Se mantienen las reglas de separación: `cex` y `bht` no se importan entre sí, ambos usan `core` y `techniques`, y un módulo nuevo se agrega sin tocar los existentes.

### Versiones comprobadas el 25-12-2026

- **PyPI:** existen todas las versiones indicadas y tienen instalador compatible con Python 3.14 en Windows de 64 bits.
- **npm:** existen htmx 2.0.11, Bootstrap 5.3.9, Tabulator 6.7.1 y ECharts 6.1.0.
- **Sin comprobar:** paquetes de NuGet, SDK de .NET, Visual Studio y actualización de SQL Server. Verifícalos al crear la solución, antes de fijarlos.

## 3. Arquitectura

```
Internet ──HTTPS──> IIS ──> Platform.Web (MVC, Identity, HTMX)
                              │          │
                              │          └─ HTTP solo 127.0.0.1 ─> engine (FastAPI) ─> Parquet
                              ▼
                         SQL Server <── Platform.Jobs (servicio Windows, Hangfire)
                              ▲              └─ lanza procesos: engine run <job.json>
                              │
              Platform.DimensionsReader (servicio Windows, x86 o x64,
              equipo con licencia; solo conexiones salientes)
                              └─ escribe Parquet en una carpeta interna
```

Decisiones:

1. **Hangfire corre en un servicio Windows aparte, no dentro de IIS.** Un reciclaje de IIS cortaría los procesos largos.
2. **El lector de Dimensions no abre ningún puerto.** Toma trabajos de una cola propia llamada `dimensions`, lee el par MDD/DDF y deja Parquet más un manifiesto. Así nunca queda expuesto.
3. **Procesos largos por línea de comandos; consultas rápidas por FastAPI.** El proceso informa avance por la salida estándar, una línea JSON por evento. Cancelar termina el proceso y borra los archivos temporales.
4. **El motor no conoce usuarios ni clientes.** La web resuelve permisos y entrega identificadores de conjuntos ya autorizados. El motor exige una clave interna y escucha solo en `127.0.0.1`.
5. **Los resultados se escriben en una carpeta temporal y se renombran al terminar.** Nunca hay un resultado a medias visible.

### Organización del código

```
src/Platform.Web/                MVC, vistas, wwwroot
src/Platform.Domain/             entidades y reglas, sin dependencias
src/Platform.Infrastructure/     EF Core, archivos, cliente del motor
src/Platform.Jobs/               servicio Windows con Hangfire
src/Platform.DimensionsReader/   servicio Windows, OleDb + COM, Parquet.Net
src/Platform.Contracts/          mensajes entre procesos
engine/pyproject.toml            uv
engine/src/engine/core/          metadata, mapping, waves, bases
engine/src/engine/techniques/    tables, significance, weighting, drivers, multivariate
engine/src/engine/modules/cex/
engine/src/engine/modules/bht/
engine/src/engine/readers/spss/
engine/src/engine/exporters/     excel_tables, excel_client, spss, html, pptx
engine/src/engine/coding/
engine/src/engine/api/
tests/dotnet/   tests/python/   tests/fixtures/synthetic/
```

Agrega una prueba que falle si `modules/cex` importa `modules/bht`, o al revés. Los exportadores se registran por nombre en un catálogo: la base BVC será una entrada más, sin supuestos sobre su estructura.

## 4. Modelo de datos

### SQL Server

| Grupo | Tablas | Notas |
|---|---|---|
| Acceso | `Client`, `AspNetUsers`, `UserStudyAccess` | Un usuario cliente pertenece a un solo `ClientId` |
| Estudio | `Study` (módulo CEX o BHT), `Wave`, `Brand`, `BrandPeriod`, `Category` | `Brand.MasterCode` no cambia nunca |
| Carga | `SourceFile` (SHA-256, tamaño, usuario, fecha), `DataVersion`, `ValidationReport`, `ValidationIssue` | `Severity`: `Blocking` o `Warning` |
| Metadatos | `Variable`, `ValueLabel`, `MultipleResponseSet`, `MissingRule`, `PersonalDataFlag` | Por versión de datos |
| Mapeo | `Concept`, `MappingVersion`, `MappingItem`, `MappingTemplate` | `Status`: `Suggested`, `Approved`, `Rejected`, `Unmapped` |
| Olas | `WaveChange`, `WaveChangeResolution`, `SeriesBreak` | `Resolution`: `Equivalent`, `Recode`, `New`, `Discontinued` |
| Pesos | `WeightVersion`, `WeightTarget`, `WeightDiagnostic` | Inmutables |
| Reglas | `RuleSetting` | Valor, alcance, estado, quién y cuándo confirmó |
| Tablas | `TablePlan`, `TablePlanVersion` | Definición en JSON |
| Abiertas | `CodeBook`, `CodeBookVersion`, `Code`, `CodingBatch` | Las asignaciones van en Parquet |
| Resultados | `CalculationRun`, `ResultArtifact` | Índice; los valores van en Parquet |
| Entrega | `Deliverable`, `Publication`, `DownloadLink` | `DownloadLink` guarda hash del token y vencimiento |
| Control | `AuditEvent`, tablas de Hangfire | `AuditEvent` solo admite inserciones |

Toda tabla con datos de un cliente lleva `ClientId`, filtro global de EF Core e índice que empieza por `ClientId`.

### Parquet

```
/data/original/{sourceFileId}/                     original sin cambios
/data/micro/study={id}/wave={yyyymm}/v={n}/responses.parquet
                                          /brand.parquet      encuestado x marca (BHT)
                                          /loops/{name}.parquet
                                          /pii.parquet        acceso restringido
                                          /open_text.parquet
/data/weights/study={id}/wave={yyyymm}/{weightId}.parquet
/data/coding/study={id}/question={code}/v={n}.parquet
/data/results/study={id}/{runKey}.parquet
```

Agregar o reemplazar una ola escribe otra versión de esa ola. La historia no se reprocesa.

### Estados de una respuesta

| Estado | Significado | En la base | En las salidas |
|---|---|---|---|
| `answered` | Respondió | Cuenta | Valor |
| `no_answer` | No sabe o no responde | Según el mapeo | Categoría propia |
| `not_applicable` | Fuera del filtro | No cuenta | No se muestra |
| `not_asked` | No se preguntó en la ola o no se rotó la marca | No cuenta | «No se preguntó», nunca 0% |

### Clave de resultado

`runKey = sha256(dataVersion + mappingVersion + weightVersion + ruleSetVersion + codingVersion + engineVersion + request)`. Si cambia cualquiera, el resultado anterior deja de usarse. Es lo que muestra «Cómo reproducir estos resultados» en la pantalla 11.

## 5. Mapa de pantallas

| N.º | Mockup | Ruta | Controlador | Roles | Fase |
|---|---|---|---|---|---|
| 01 | `Main` | `/estudios` | `StudiesController` | Internos | 1 |
| 02 | `Carga` | `/estudios/{id}/olas/{ola}/carga` | `UploadsController` | Administrador, Procesamiento | 1 |
| 03 | `Mapeo` | `/estudios/{id}/olas/{ola}/mapeo` | `MappingController` | Administrador, Procesamiento | 1 |
| 04 | `CambiosOla` | `/estudios/{id}/olas/{ola}/cambios` | `WaveChangesController` | Administrador, Procesamiento | 1 |
| 05 | `Ponderacion` | `/estudios/{id}/olas/{ola}/ponderacion` | `WeightingController` | Administrador, Procesamiento | 2 |
| 06 | `Codificacion` | `/estudios/{id}/olas/{ola}/abiertas/{pregunta}` | `CodingController` | Administrador, Procesamiento | 3 |
| 07 | `Tablas` | `/estudios/{id}/tablas/{plan}` | `TablesController` | Internos | 2 |
| 08 | `Drivers` | `/estudios/{id}/drivers` | `DriversController` | Internos | 5 |
| 09 | `DashboardCEX` | `/estudios/{id}/cex` | `CexController` | Internos | 3 y 6 |
| 10 | `DashboardBHT` | `/estudios/{id}/bht` | `BhtController` | Internos | 4 y 6 |
| 11 | `Entregables` | `/estudios/{id}/olas/{ola}/entregables` | `DeliverablesController` | Administrador, Analista | 6 |
| 12 | `Administracion` | `/administracion` | `AdminController` | Administrador | 1 y 7 |
| 13 | `ClienteAcceso` | `/ingresar` | Identity | Todos | 1 y 7 |
| 14 | `ClienteInicio` | `/portal` | `PortalController` | Cliente | 7 |
| 15 | `ClienteDashboard` | `/portal/{publicacion}/dashboard` | `PortalController` | Cliente | 7 |
| – | `PptCEX`, `PptBHT` | Plantillas de PowerPoint | `exporters/pptx` | – | 6 |
| – | `Barra`, `Menu`, `BarraCliente` | Vistas parciales en `Views/Shared` | – | – | 1 |

El menú oculta lo que el rol no puede usar. El servidor lo rechaza igualmente.

## 6. Comportamiento por pantalla

**01 Estudios.** «Requiere una decisión» lista cambios sin resolver, sugerencias sin aprobar y entregables por revisar. «Trabajos» se actualiza con HTMX cada 3 segundos mientras haya trabajos activos. Cada trabajo tiene avance, cancelar, reintentar y registro. Sin estudios: mensaje con el botón «Nuevo estudio».

**02 Carga y validación.** Acepta `.sav`, `.zsav` o el par MDD y DDF. Calcula la huella mientras recibe el archivo. Si la misma huella ya existe en el estudio, avisa. Pasos: Archivo, Lectura, Validación, Mapeo, Cambios entre olas, Cálculo. «Continuar al mapeo» se activa cuando no quedan errores que bloquean. Efecto propuesto por control, por confirmar:

| Control | Efecto |
|---|---|
| Archivo ilegible, MDD y DDF que no corresponden, ID duplicados, ID vacío | Bloquea |
| Peso existente nulo o negativo | Bloquea si se usa ese peso |
| Valores fuera de rango o sin etiqueta, variables vacías, fechas fuera de la ola, diferencias con la ola anterior | Advertencia |

**03 Mapeo de variables.** Tabulator con selección de fila; el panel derecho se carga con HTMX. La sugerencia combina parecido de etiqueta, opciones y estudios anteriores. El nivel de confianza ordena el trabajo, nunca aprueba por sí solo. «Aprobar sugeridas sobre 90%» pide confirmación y registra al usuario. Guardar crea otra versión del mapeo.

**04 Cambios entre olas.** Cada cambio admite Equivalente, Recodificar, Nueva o Discontinuada. «Aplicar y continuar» se activa con todos resueltos. Recodificar abre una tabla de código antiguo a código nuevo. Escala o texto modificado de forma relevante crea un `SeriesBreak`: el gráfico corta la línea y muestra la nota, también en Excel, HTML y PowerPoint. El mockup permite probar la selección.

**05 Ponderación.** Métodos: peso existente, celdas y rim. Muestra eficiencia, base efectiva, mínimo, máximo, iteraciones y metas frente a resultados. Si no converge, el peso no se puede usar. Validaciones: metas que suman 100% por variable y ninguna categoría con meta y sin casos.

**06 Preguntas abiertas.** Agrupa idénticos y similares con RapidFuzz. Estados: Pendiente, Sugerida (paso interno, equivale a pendiente), Codificada y Revisada. Solo lo Revisado entra a las tablas. La importación desde Excel valida ID, códigos y versión del libro antes de guardar. Los textos no salen del servidor.

**07 Tablas de banner.** Constructor a la izquierda, vista previa a la derecha. Siempre visibles: casos sin ponderar, base ponderada y base efectiva. Convención de marcas en la sección 8. «Procesar» lanza un trabajo; la vista previa usa consulta rápida.

**08 Drivers y multivariado.** Correlación, regresión, Shapley y Johnson. Siempre muestra casos usados, tratamiento de perdidos, R², VIF y el aviso de asociación, no causa. Los cortes de la matriz son los promedios [por confirmar]. Factores y segmentos se guardan como variables con la semilla usada.

**09 Dashboard CEX.** Secciones: resumen, tendencias, atributos, journey, lealtad y fuga, verbatims. Un filtro recalcula todos los bloques. Lealtad y fuga muestran «Sin calcular» hasta recibir las fórmulas.

**10 Dashboard BHT.** Secciones: resumen, funnel, tendencias, imagen, publicidad y brand equity. Una etapa mayor que la anterior muestra «(!)» y un aviso. Los periodos sin pregunta cortan la línea. El color sigue a la marca, no a su posición.

**11 Entregables.** Antes de publicar se compara cada indicador en Excel, SPSS, HTML y PowerPoint. Una diferencia bloquea. Solo se publica lo aprobado y sin reglas por confirmar. Publicar y despublicar piden confirmación y quedan en la auditoría. La base cliente excluye datos personales por defecto.

**12 Administración.** Reglas de cálculo, usuarios, auditoría, retención y respaldos. Los textos entre corchetes son datos que faltan.

**13 Acceso.** Correo y contraseña, luego código de 6 dígitos. El mensaje de error no indica si el correo existe. Bloqueo temporal tras varios intentos fallidos.

**14 Mis estudios.** Solo publicaciones vigentes del cliente. La descarga pasa por la aplicación, nunca por una ruta directa al archivo.

**15 Dashboard del cliente.** Filtros por canal y zona de ejemplo; los reales se eligen al publicar. En el mockup, «App» y toda combinación con menos de 30 casos muestran el mensaje de base insuficiente, y «Autoservicio» muestra la advertencia.

**Estados comunes:** cargando (esqueleto con el mismo alto), vacío (qué falta y cómo resolverlo), error (qué pasó, qué hacer y código de registro), sin permiso (404 para recursos de otro cliente).

## 7. Reglas de cálculo

Todas viven en `RuleSetting`. «Dada» viene de la especificación. «Por confirmar» se puede usar en pruebas y no se puede publicar.

| Regla | Definición | Estado |
|---|---|---|
| NPS, escala 0 a 10 | % 9-10 menos % 0-6 | Dada |
| NPS, otras escalas | Cortes configurables | Por confirmar |
| CSAT | Top 2 Box, más Top Box, Bottom 2 Box, media y distribución | Por confirmar |
| Satisfacción neta, 1 a 7 | % 6-7 menos % 1-4 | Dada |
| Satisfacción neta, otras escalas | Cortes configurables | Por confirmar |
| CES favorable | En el mockup, 6 y 7 en escala 1 a 7. Es un supuesto del diseño | Por confirmar |
| Lealtad | Recompra, permanencia e índice compuesto | Falta fórmula |
| Riesgo de fuga | Reglas visibles y editables | Falta fórmula |
| Conocimiento espontáneo | Incluye Top of Mind | Dada |
| Conocimiento total | Espontáneo o ayudado, cada persona una vez | Dada |
| Conversión | Etapa actual / etapa anterior | Dada |
| Perfil de imagen | Observado menos esperado. Esperado del mockup: total de fila × total de columna / total general. Es un supuesto del diseño | Por confirmar |
| Brand equity | Componentes y pesos | Falta fórmula |
| Base efectiva | (Σ pesos)² / Σ pesos² | Dada |
| Trimestre fijo, periodos móviles y YTD | Una sola base con todas las encuestas del periodo, con ponderación propia opcional. Nunca se promedian resultados mensuales. Se compara con un periodo sin encuestas en común | Definido por la empresa; comparación propuesta |
| Base mínima | Menos de 30 se oculta; 30 a 49 con advertencia; casos sin ponderar | Por confirmar |
| Límites de peso y convergencia | 0,30 a 3,00; 200 iteraciones; 0,000001. Valores del diseño | Por confirmar |
| Cierre por inactividad y vencimiento de enlaces | 15 minutos y 24 horas. Valores del diseño | Por confirmar |

El promedio de categoría excluye a las marcas no preguntadas en el periodo.

## 8. Significancia

- Dos colas. 95% con mayúscula, 90% con minúscula. La letra se escribe en la columna con el valor **mayor** y nombra la columna menor.
- Se compara dentro del mismo banner. Total no se compara con sus columnas porque comparten encuestados.
- Contra la ola anterior: `▲` y `▼` al 95%; con punto (`▲·`, `▼·`) al 90%. Se puede elegir otra referencia.
- Proporciones: prueba z con proporción combinada. Medias: prueba t con varianzas separadas. Ambas con base efectiva. La variante exacta se fija al comparar con tablas de referencia.
- NPS: varianza `p + d − (p − d)²`, donde `p` es promotores y `d` detractores.
- Columnas que comparten encuestados, como sets múltiples o marcas evaluadas por la misma persona: prueba para muestras superpuestas, o «no corresponde».
- Una celda oculta no se prueba ni aparece como letra en otra columna.

## 9. Sistema visual

Base: el aspecto de **Ips-GestionRequerimientoDP** (`wwwroot/css/site.css` y `app.css`) sobre Bootstrap 5.3. Comparte los tokens de «Ipsos Honorarios», navy `#121b5a` y teal `#14a19e`. `estilos.css` ya los trae. Al integrarlo, los tokens reemplazan las variables `--bs-*`.

Estructura común con esa aplicación:

- **Barra superior** navy: sello circular teal, nombre y contexto, «Cargar ola» en botón blanco, avatar con nombre y rol, y «Salir». «Cargar ola» solo se muestra a los roles que pueden cargar.
- **Menú lateral** blanco de 232 px con íconos Lucide. El ítem activo lleva fondo teal claro y una barra teal a la izquierda. El contador rojo suma los pendientes de todos los estudios del usuario: asociaciones por aprobar, cambios sin resolver y entregables por revisar.
- **Bajo 992 px** el menú pasa a una fila de píldoras.
- **Tablas** de encabezado gris claro en mayúsculas pequeñas; la fila bajo el cursor se marca en teal claro. Las tablas de banner conservan mayúsculas y minúsculas para que quepan los nombres de columna.
- **Indicadores**: rótulo teal en mayúsculas, valor de 40 px y nota.
- **Ingreso**: recuadro centrado de 440 px con banda navy.
- **Modo oscuro** por preferencia del sistema o con `data-theme`. Las láminas de PowerPoint no cambian.

| Clase del mockup | Uso en la aplicación |
|---|---|
| `.btn`, `.btn.sec`, `.btn.peligro`, `.btn.mini` | `.btn-primary`, `.btn-outline-secondary`, `.btn-outline-danger`, `.btn-sm` |
| `.card` | `.card` + `.card-body` |
| `.b` + `neutral`, `info`, `warning`, `danger`, `success` | Vista parcial `_StatusBadge.cshtml` |
| `.aviso` | `.alert` sin borde |
| `.t`, `.t.densa`, `.t.banner` | Tema de Tabulator y tablas Razor |
| `.inp`, `.campo`, `.chk` | `.form-control`, `.form-label`, `.form-check` |
| `.seg`, `.tabs` | `.btn-group`, `.nav-underline` |
| `.kpi-card`, `.kick`, `.kpi` | `KpiCard`, `.card-kicker`, `.kpi-value` de la referencia |
| `.topbar`, `.sello`, `.avatar`, `.menu`, `.cnt` | `.topbar`, `.brand-mark`, `.avatar`, `.side` + `.nav-i`, `.cnt` |
| `.btn.claro`, `.btn.navy` | `.btn-light`, `.btn-onnavy` |
| `.chip`, `.pasos` | `.chip`, `.steps` |

- **Series de gráficos, en orden fijo:** `#3346b8`, `#0f9390`, `#d0741f`, `#b0487f`. Pasaron la prueba de daltonismo y contraste sobre blanco. Contexto: `#8b91a8`. Desde la quinta serie, usa paneles separados o «Otras».
- **Series en modo oscuro:** `#8c9bf5`, `#2fb5b1`, `#e8954a`, `#dc7fb0`. Falta comprobarlas con la prueba de daltonismo.
- **Divergente:** naranja `#d0741f`, blanco, azul `#3346b8`.
- El color nunca es el único indicio: estado con texto, series con nombre.
- Formato chileno: `1.204`, `60,8%`, `25-12-2026`. El signo menos es `−`. En Excel los números van como números con formato, no como texto.
- Fuentes: IBM Plex Sans y Mono servidas desde `wwwroot/fonts`. No uses Google Fonts en producción. El HTML sin conexión las lleva incrustadas o usa la fuente del sistema.
- Controles de 36 px y compactos de 30 px, como en la referencia. Foco visible de 2 px. Las tablas anchas se desplazan dentro de su caja.
- Falta el logo. La barra usa el sello «CB» hasta recibirlo.

## 10. Seguridad y aislamiento entre clientes

Tres controles independientes:

1. **Política de autorización** por recurso en cada acción, con `StudyId` y `ClientId` resueltos en el servidor.
2. **Filtro global de EF Core** por `ClientId`. `IgnoreQueryFilters` queda prohibido fuera de una lista revisada.
3. **Acceso a archivos** solo por identificador ya autorizado. Los filtros de EF no protegen Parquet, el motor ni los entregables, por eso este control es obligatorio.

Además:

- Identificadores públicos no secuenciales. Recurso ajeno responde 404 y queda en la auditoría.
- Supresión por base mínima en el motor, antes de responder. La respuesta oculta no incluye el valor ni en atributos ni en JSON.
- **Riesgo por diferencia:** si se oculta una sola categoría, se puede deducir restándola del total. Decidir si se oculta también una segunda categoría.
- El HTML sin conexión lleva solo combinaciones de filtros calculadas al publicar, con la misma supresión. No incluye respuestas individuales.
- La base cliente en Excel sí tiene una fila por encuestado, así que la supresión no aplica allí. Requiere permiso explícito por publicación.
- Antifalsificación en todos los formularios, incluidos los de HTMX. CSP sin scripts externos. ECharts, Tabulator y HTMX desde `wwwroot`.

## 11. Lector MDD/DDF

Primera tarea técnica del proyecto. Punto de partida según el manual de UNICOM Intelligence 7.5; confirmar con la versión instalada:

```
Provider=mrOleDB.Provider.2;
Data Source=mrDataFileDsc;
Location=<ruta del .ddf>;
Initial Catalog=<ruta del .mdd>
```

- Fuente: https://support.unicomsi.com/manuals/intelligence/75/Desktop%20User%20Guides/DataManagementScripting.042.069.html
- Trabaja sobre una copia en carpeta temporal y abre el MDD en modo lectura. El original nunca se abre directamente.
- Confirma si los componentes son de 32 o 64 bits. Eso define `PlatformTarget`.
- Prueba en el contexto real: cuenta de servicio, sin sesión de usuario abierta y con la licencia activa. Que funcione en consola no basta.
- Lee los casos con el proveedor OLE DB y la estructura con MDM. Conserva la jerarquía de grillas y loops, además de la vista plana.
- Aprobación: igual número de casos y mismas frecuencias que Dimensions en categóricas simples, múltiples, grilla, loop, numérica, texto y fecha. **Si falla, detente e informa.**

## 12. Contrato entre C# y Python

```json
{
  "jobId": "guid",
  "type": "banner_tables",
  "dataset": { "studyKey": "s_12", "waves": ["202611"], "dataVersion": 2 },
  "mappingVersion": 5, "weightVersion": "rim_v3", "ruleSetVersion": 4,
  "request": {},
  "output": "/data/tmp/{jobId}/"
}
```

Eventos por salida estándar: `{"type":"progress","done":41,"total":64}`, `{"type":"warning",...}`, `{"type":"result","path":...,"sha256":...}`. Código de salida: 0 correcto, 2 error de datos sin reintento, 1 error técnico con reintento, máximo 3. Los modelos Pydantic generan un esquema JSON que las pruebas de C# validan.

## 13. Qué se puede hacer en Claude Code Web

Claude Code Web clona el repositorio en una máquina virtual de Anthropic. No es el servidor Windows de la empresa: no tiene IIS, ni Dimensions, ni acceso a la red interna.

| Tarea | Dónde |
|---|---|
| Motor Python, exportadores y sus pruebas | Claude Code Web |
| Vistas Razor, controladores y pruebas C# que no dependan de Windows | Claude Code Web, si el entorno permite instalar el SDK de .NET |
| `DimensionsReader`: compilación x86/x64 y prueba con MDD/DDF | Equipo Windows con licencia |
| IIS, servicios Windows, SQL Server y restauración | Servidor Windows de prueba |
| Pruebas integradas en cada cambio | GitHub Actions, con un ejecutor propio en Windows para el lector |

Entrega el lector con una interfaz `ICaseReader` y un lector falso con datos sintéticos, para avanzar sin Dimensions. Ese lector falso no aprueba la fase 0.

Los permisos del entorno deben permitir PyPI, npm y NuGet. Un ejecutor propio conectado a un repositorio puede correr código de ese repositorio: úsalo solo en uno privado y con aprobación previa.

## 14. Fases y ajustes propuestos

Se mantienen las fases 0 a 8. La especificación tiene cinco cruces que conviene aprobar así:

| Cruce | Ajuste propuesto |
|---|---|
| La fase 1 registra usuario y fecha, pero la seguridad está en la 7 | Identity, roles, filtro por cliente y auditoría desde la fase 1. En la 7 quedan portal, segundo factor y endurecimiento |
| Drivers es un indicador CEX (fase 3), pero se construye en la 5 | La fase 3 se aprueba sin drivers |
| CEX y BHT se aprueban antes de tener dashboards (fase 6) | En 3 y 4 se validan por tablas en Excel. Los dashboards internos se muestran como avance |
| La fase 6 crea el SPSS de salida, pero conservar sets, fechas y tildes se debe probar al inicio | Prueba de ida y vuelta de SPSS en la fase 1 |
| La prueba de volumen está en la fase 7 | Prueba temprana de 180 olas en la fase 1; la formal sigue en la 7 |

### Prueba temprana de volumen

180 olas, 1.000.000 de encuestas y 1.500 variables sintéticas. Mide un filtro de dashboard (menos de 3 s) y una tabla de banner común (menos de 10 s) en el servidor definido.

## 15. Pruebas mínimas

| Área | Prueba |
|---|---|
| Indicadores | Casos pequeños calculados a mano, uno por indicador |
| Casos límite | Perdidos, base cero, marca no preguntada, peso nulo, escala invertida |
| Propiedades (Hypothesis) | NPS entre −100 y 100; total ≥ espontáneo ≥ Top of Mind; rim cumple las metas si ningún límite actúa; Shapley suma R² |
| Origen | Mismo estudio en SPSS y MDD/DDF con resultados idénticos |
| SPSS de salida | Sets múltiples, textos largos, fechas, tildes y perdidos se conservan |
| Consistencia | Mismo valor en Excel, SPSS, HTML y PowerPoint |
| Aislamiento (Playwright) | Usuario de B prueba cada ruta e identificador de A: siempre 404 |
| Supresión | Toda combinación con menos de 30 casos no expone el valor en HTML ni JSON |
| Referencia | Un CEX y un BHT ya entregados, con diferencias explicadas |

## 16. Pendientes para la fase 0

- [ ] MDD + DDF y `.sav` de prueba, anonimizados
- [ ] Un CEX y un BHT procesados, con tablas finales y detalle de las pruebas usadas
- [ ] Dos olas de un tracking con cambios de cuestionario
- [ ] Versión de Dimensions, 32 o 64 bits, y permiso de licencia para un servicio automático
- [ ] Características del servidor, edición de SQL Server y forma de acceso desde internet
- [ ] Fórmulas de lealtad, riesgo de fuga y brand equity
- [ ] Reglas «Por confirmar» de la sección 7
- [ ] Decisión sobre supresión de una segunda categoría
- [ ] Plazos de retención y frecuencia de respaldos
- [x] Términos de uso del módulo SPSS I/O: no aplican. La salida usa pyreadstat, de licencia Apache 2.0, y no pyspssio
- [ ] Logo en SVG y confirmación de colores y tipografía para este producto

## 17. Primer mensaje sugerido para Claude Code Web

> Lee `docs/design/README-handoff.md` completo y revisa los mockups de `docs/design/mockups/`. Estamos en la fase 0. No avances a la fase 1. Crea la estructura de la solución, el contrato `ICaseReader`, un lector falso con datos sintéticos y el proyecto `Platform.DimensionsReader`, con instrucciones para ejecutarlo en nuestro equipo Windows. Incluye un comparador de casos y frecuencias. Al terminar, muestra las pruebas y qué falta.

## 18. Cómo mantener este documento

Todo cambio de diseño actualiza este archivo en la misma entrega:

1. Cambia la sección afectada y, si corresponde, el mapa de pantallas.
2. Sube la versión: **mayor** si cambia una regla de cálculo, el modelo de datos o un permiso; **menor** si se agrega una pantalla o un estado; **parche** si cambia un texto o el aspecto.
3. Agrega una fila al registro, con las pantallas y lo que se debe tocar en el código.

En el repositorio, el cambio entra por pull request con los mockups y este archivo juntos. Si el código se aparta del diseño por una razón técnica, regístralo aquí en vez de dejar la diferencia sin explicar.

### Registro de cambios

| Versión | Fecha | Pantallas | Cambio | Impacto en el código |
|---|---|---|---|---|
| 1.0.0 | 25-12-2026 | Todas | Primera versión: 15 pantallas, 2 láminas y 3 componentes | Punto de partida |
| 1.0.1 | 25-12-2026 | Todas las pantallas y componentes; no las láminas | Aspecto alineado con Ips-GestionRequerimientoDP. «Cargar ola» pasa de Estudios a la barra superior y el menú suma contadores | `site.css`, `_Menu.cshtml`, `_Barra.cshtml`, vista de ingreso y consulta de pendientes |
| 1.1.0 | 26-12-2026 | Todas las pantallas; láminas | Primera implementación con datos sintéticos. La aplicación se llama ProcesamientoDeDatos. Desviaciones: ver la lista siguiente | `src/`, `engine/`, `tests/` |
| 2.0.0 | 26-12-2026 | Ingreso, Estudios, Carga, Mapeo, Cambios, Ponderación, Tablas, Drivers, Dashboard CEX, Entregables, Administración y portal | Casos reales de CEX desde SPSS, con SQL Server y cuentas individuales. Pantallas nuevas: primera cuenta, contraseña nueva, segundo factor, nueva ola y contraseña temporal. La demostración no cambia | `Platform.Infrastructure/Data`, `Accounts.cs`, `StudyWorkflow.cs`, `EngineHost.cs`, `engine/readers/spss` |
| 2.1.0 | 27-12-2026 | Estudios, nueva ola, Carga | Casos reales de CEX desde MDD + DDF. Desviaciones: ver la lista siguiente | `engine/readers/dimensions`, `StudyWorkflow.cs`, `ProcessingController.cs` |
| 2.2.0 | 27-12-2026 | Entregables | Base procesada en SPSS. Desviaciones: ver la lista siguiente | `engine/exporters/spss.py`, `Deliverables.cshtml`, `DeliverablesController.cs` |
| 2.3.0 | 31-12-2026 | Procesos (nueva), Entregables | Tablas con la forma de la ficha comercial. Desviaciones: ver la lista siguiente | `engine/process`, `ProcessesController.cs`, `Processes.cshtml`, `Process.cshtml` |
| 2.4.0 | 31-12-2026 | Autorización de datos (nueva), Mapeo, Base de datos, Entregables | Las variables ya no se protegen solas: se ocultan las elegidas en quienes no autorizan. Desviaciones: ver la lista siguiente | `readers/spss/consent.py`, `ConsentController.cs`, `Consent.cshtml` |
| 3.0.0 | 28-12-2026 | Ponderación, Tablas, Drivers, dashboards, Entregables y portal | Trimestre fijo, periodos móviles y YTD como una sola base, con peso, entregables y publicación propios | `core/waves.py`, `service.py`, `Period.cs`, `_PeriodFilters.cshtml`, `_PeriodNote.cshtml` |

#### Reglas de la versión 3.0.0

- Un periodo junta las encuestas de sus olas y se calcula una vez. Sin ponderación propia, cada encuesta conserva el peso de su ola.
- El trimestre fijo es de calendario y el mismo desde cualquiera de sus olas. Un mes sin datos se avisa y no se inventa.
- La comparación es el trimestre anterior, los meses previos a la ventana o los mismos meses del año pasado. Antes un móvil se comparaba con el de la ola anterior, que compartía encuestas: la prueba no valía.
- La ponderación de un periodo tiene su propia versión y no vence lo aprobado de sus olas.
- El plan de tablas permite elegir la ola de referencia; en un periodo, la referencia es siempre la anterior.

#### Desviaciones de la versión 2.4.0

- Reemplaza la regla de excluir siempre los datos personales. El lector guarda todas las variables; reconocer un nombre o un teléfono solo sirve para proponerlo en la regla.
- «Autorización de datos» es una pantalla nueva, solo con casos reales, para Administrador y Procesamiento. La regla es del estudio y vale para todas sus olas. Guardarla o quitarla queda en auditoría y vence los entregables.
- «Sin respuesta» viene marcado como «no autoriza». Una ola sin la pregunta cuenta como sin respuesta.
- En Excel y en pantalla la celda dice «No autoriza»; en SPSS queda vacía. Si se oculta una nota, también su grupo en el .sav.
- Las cifras agregadas no cambian. Si se ocultan los comentarios, los de quienes no autorizan no se codifican en «Preguntas abiertas».
- La base cliente trae todas las variables no excluidas en Mapeo, con etiquetas y comentarios. El permiso de descarga por publicación sigue igual.
- Los comentarios del dashboard conservan ocultos los teléfonos y correos escritos en ellos.
- Sin regla no se bloquea la publicación: se avisa.

#### Desviaciones de la versión 2.3.0

- «Procesos» es una pantalla nueva, solo con casos reales. Lee la ficha comercial en Excel y propone un proceso por bloque: preguntas, banners y abiertas por notas. Lo que no se encuentra se informa; nada se adivina.
- Un proceso muestra todas las bases, también las menores a la mínima, y no lleva letras de significancia. Por eso es interno: no se revisa ni se publica. «Tablas de banner» sigue con sus reglas.
- Las filas y columnas sin casos no se muestran. La satisfacción neta aparece en 1 a 7 y en las escalas con cortes escritos en Mapeo; en otras, solo la distribución, la media y la desviación.
- «Desviación típica» es la de la muestra (n − 1). Con peso, usa la base efectiva y se ven las bases sin ponderar y ponderada.
- Los temas de una codificada no vienen en el MDD, el DDF ni el .sav: se importan de un proceso anterior o se escriben.
- «Abiertas codificadas» trae comentarios, completos desde la versión 2.4.0.
- La base de clientes con nombre y teléfono, que algunas fichas piden, sale en la base cliente desde la versión 2.4.0.
- El Excel no lleva logotipo.
- El lector de grillas acepta `LevelId:C1` y numeración por entrevista, que es como las escribe Dimensions. Con un estudio real con dos loops, los procesos dieron las mismas cifras que los del equipo.

#### Desviaciones de la versión 2.2.0

- El .sav se escribe con pyreadstat, no con pyspssio: no incluye código de IBM ni necesita SPSS instalado. Falta abrir uno en SPSS Statistics; se comprobó leyéndolo de vuelta.
- Es para el equipo: incluye comentarios, con teléfonos, correos y RUT ocultos, y no se publica al cliente. Cada descarga queda en la auditoría.
- Los sets múltiples van como una variable «No / Sí» por opción, sin la definición de set de SPSS, que pyreadstat no escribe.
- El peso va en la variable PESO, pero el archivo no lo trae activado.
- Los nombres que SPSS no admite se ajustan y la etiqueta conserva el original. Si una variable tiene más códigos sin respuesta de los que SPSS permite, se unen en un rango.

#### Desviaciones de la versión 2.1.0

- El par MDD + DDF se lee en el motor, sin Dimensions: el MDD es XML y el DDF es SQLite. La sección 11 pedía el proveedor OLE DB; `Platform.DimensionsReader` queda para contrastar.
- La aprobación de la sección 11 sigue pendiente: falta comparar un estudio de la empresa con las frecuencias de Dimensions. Las pruebas usan archivos inventados y dan lo mismo que el SPSS con los mismos casos. Un estudio real sin grillas dio los mismos recuentos que su DDF.
- Grillas, loops y múltiples se abren en columnas. El número interno de categoría no se usa como código, porque cambia entre archivos.
- Las tablas del DDF con más de 2000 columnas se leen con un lector propio del formato SQLite. El archivo .dzf se trata como ZIP, por confirmar.

#### Desviaciones de la versión 2.0.0

Con casos reales:

- Cada decisión de mapeo se comprueba en el motor con todos los casos. Escala, dirección, cortes y códigos especiales sí se aplican. Filtro y base por variable no se ofrecen.
- Una variable sin concepto es «propia»: sirve en tablas y en la base cliente. «Excluida» la saca de todo.
- La sección 4 se guarda en parte como JSON: mapeo, cambios, pesos, codificación y plan de tablas van en `Study.StateJson`, con control de versión de fila. Olas, archivos, entregables, publicaciones, enlaces, reglas y auditoría tienen tabla propia.
- No hay filtro global por `ClientId` en EF Core: el acceso se resuelve en `PlatformStore`, y ningún controlador usa la base directamente.
- La cola de trabajos sigue en memoria. Hangfire queda pendiente.
- Solo se crean estudios CEX.
- Un archivo acumulado se separa en olas por una variable o por fecha de inicio y de término, con vista previa editable. Cada ola guarda qué casos usa, no una copia.
- Un archivo con varias olas queda en espera hasta elegir cuál se procesa. La elegida se suma al histórico; nada del histórico se reemplaza sin marcarlo. Sustituye a «Separar en olas».
- «Base de datos» es una pantalla nueva, solo de consulta: registros y valores de cada variable.
- «Eliminar registros» es una pantalla nueva. No borra datos: excluye filas del cálculo, con justificación obligatoria y auditoría, y permite restaurarlas. También entra el rol Analista.
- Una ola leída con una versión anterior del lector se avisa en Carga y en Mapeo, y se vuelve a leer desde el original guardado.
- «Equivalente» y «Recodificar» no se ofrecen cuando cambia una escala: falta una fórmula de conversión.
- Un corte escrito a mano obliga a confirmar la regla de otras escalas antes de publicar.
- No hay códigos sugeridos para preguntas abiertas. Los teléfonos, correos y documentos escritos en un comentario se reemplazan por «[dato personal]».

#### Desviaciones de la versión 1.1.0

- El nombre de la barra y del ingreso es ProcesamientoDeDatos, no el del mockup.
- Las tablas son HTML generado con Razor y HTMX. No se usa Tabulator.
- Las decisiones, los trabajos y la auditoría viven en memoria. SQL Server, Identity y Hangfire quedan para la fase 1.
- El acceso usa una contraseña y un código comunes de demostración.
- La última ola no se calcula mientras tenga ID duplicados, sugerencias de mapeo o cambios sin aplicar. Los dashboards muestran la ola anterior con un aviso.
- Dirección, filtro y base del mapeo se registran, pero el motor todavía no los aplica.
- No está «Ver como cliente» en Dashboard CEX. El portal se revisa con un usuario cliente.
- La salida SPSS figura «No disponible». La publicación de BHT queda bloqueada hasta comparar sus salidas.
- El lector MDD/DDF está escrito sin comprobar: falta un equipo Windows con licencia de Dimensions.
