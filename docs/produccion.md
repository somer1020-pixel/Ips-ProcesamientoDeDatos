# Instalar en un servidor Windows

La aplicación corre en IIS e inicia por su cuenta el motor de cálculo, que solo atiende a ese mismo servidor. Los datos quedan en SQL Server y en una carpeta fuera del sitio.

## 1. Requisitos

- Windows Server con IIS y el [Hosting Bundle de ASP.NET Core 10](https://dotnet.microsoft.com/download/dotnet/10.0)
- SQL Server, con una base vacía llamada `ProcesamientoDeDatos`
- [SDK de .NET 10](https://dotnet.microsoft.com/download) y [uv](https://docs.astral.sh/uv/) para publicar
- Un certificado HTTPS para la dirección del sitio

## 2. Publicar

Ejecute esto en el servidor, dentro de una copia del repositorio. Cambie las rutas y el nombre del SQL Server.

```powershell
.\scripts\publicar.ps1 -Destino C:\Apps\ProcesamientoDeDatos -Datos D:\ProcesamientoDeDatos -Servidor SQLPROD01
```

## 3. Crear las tablas

Ejecute `docs/sql/crear-base.sql` sobre la base, con una cuenta que pueda crear tablas. En cada actualización, ejecútelo de nuevo antes de iniciar el sitio: solo aplica lo que falta.

```powershell
sqlcmd -S SQLPROD01 -d ProcesamientoDeDatos -E -b -f 65001 -i C:\Apps\ProcesamientoDeDatos\crear-base.sql
```

## 4. Sitio en IIS

Cree un grupo de aplicaciones `ProcesamientoDeDatos`, sin código administrado, y un sitio con enlace HTTPS que apunte a `C:\Apps\ProcesamientoDeDatos\web`. Configure el grupo así:

| Opción | Valor | Motivo |
|---|---|---|
| Procesos de trabajo máximos | 1 | El estado se mantiene en un solo proceso |
| Deshabilitar reciclaje superpuesto | Verdadero | Evita dos procesos a la vez |
| Modo de inicio | AlwaysRunning | El motor inicia con el sitio |
| Tiempo de inactividad | 0 | No detiene cálculos en curso |

## 5. Permisos de la cuenta del sitio

| Recurso | Permiso para `IIS APPPOOL\ProcesamientoDeDatos` |
|---|---|
| `C:\Apps\ProcesamientoDeDatos` | Lectura y ejecución |
| `D:\ProcesamientoDeDatos` | Modificar. Nadie más, salvo administración y respaldos |
| Base de datos | `db_datareader` y `db_datawriter` |

Si SQL Server está en otro equipo, use una cuenta de servicio del dominio en lugar de la del grupo.

## 6. Primera cuenta

Abra el sitio **desde el mismo servidor**. Mientras no haya cuentas, pide crear la de administración. Desde otro equipo esa página no se ofrece. Las demás cuentas se crean en Administración, con una contraseña temporal de un solo uso.

Si quien administra pierde su segundo factor, otra persona con ese rol puede restablecerlo. Si no hay otra, detenga el sitio y ejecute en `web`, con una cuenta que tenga acceso a la base y a los datos:

```powershell
dotnet Platform.Web.dll restablecer correo@empresa.com
```

## 7. Comprobar

`https://su-sitio/salud` responde `ok` cuando funcionan el sitio, la base y el motor. Los errores quedan en el Visor de eventos de Windows.

## 8. Respaldos

Respalde juntas la base y la carpeta de datos, con el sitio detenido o en el mismo momento: una apunta a la otra. Los respaldos contienen los archivos originales, y los casos leídos, con datos personales, y las claves del segundo factor. Guárdelos cifrados y con acceso restringido. Pruebe una restauración antes de usar la aplicación con clientes.

| Carpeta | Contenido |
|---|---|
| `studies/{estudio}/files` | Archivos originales (SPSS, o MDD y DDF) y sus casos, con todas las variables |
| `studies/{estudio}/snapshots` | Definición de cada versión calculada |
| `deliverables` | Entregables generados |
| `keys` | Claves de sesión. Si se pierden, solo hay que volver a ingresar |

## Antes de publicar resultados a un cliente

- [ ] Comparar NPS, satisfacción y una tabla de banner con un estudio que la empresa ya haya entregado
- [ ] Si el estudio viene de MDD y DDF, comparar casos y frecuencias con Dimensions: simples, múltiples, grillas, loops, numéricas y fechas
- [ ] Confirmar las reglas de cálculo en Administración
- [ ] Definir plazos de retención y frecuencia de respaldos
- [ ] Probar una restauración
- [ ] Definir la regla en «Autorización de datos» y abrir la base cliente: quien no autoriza debe mostrar «No autoriza» en cada variable elegida
