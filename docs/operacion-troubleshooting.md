# Operación, diagnóstico y recuperación

Procedimiento para soporte de EL CARRIEL 1.1.0 · Código `897d538`. Trabaja con la cuenta de Windows que instaló la versión y registra hora local, versión, módulo, identificador y resultado de cada intervención.

## Verificar el respaldo diario

El [instalador](../scripts/install_windows_production.ps1) configura las 18:00 en hora local, inicio cuando vuelva a estar disponible y exclusión de instancias simultáneas. El [ejecutable](../production_windows.py) admite `--backup` como argumento único. La tarea apunta a una carpeta de versión concreta.

```powershell
$nombre = 'EL CARRIEL - Respaldo SQLite'
$tarea = Get-ScheduledTask -TaskName $nombre
$tarea.Actions | Select-Object Execute, Arguments, WorkingDirectory
Get-ScheduledTaskInfo -TaskName $nombre |
    Select-Object LastRunTime, LastTaskResult, NextRunTime, NumberOfMissedRuns
$config = Get-Content -Raw -Encoding UTF8 -LiteralPath "$env:LOCALAPPDATA\ElCarriel\Produccion\config.json" | ConvertFrom-Json
Get-ChildItem -LiteralPath $config.backups -Filter 'inventario_sistemas-*.db' |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 5 Name, LastWriteTime, Length
```

Contrasta el último resultado `0` con la fecha de ejecución y un archivo nuevo de tamaño positivo. El sufijo `Z` del nombre representa UTC. Compara con `LastWriteTime` para usar la hora local. Un resultado correcto anterior al periodo revisado requiere investigar la ejecución pendiente.

[create_backup](../services/sqlite_backup.py) abre el origen en lectura, copia por bloques de 128 páginas a un temporal `.partial` y comprueba el límite de 60 segundos durante el progreso. Publica el archivo tras validar integridad y relaciones. El directorio predeterminado es `%LOCALAPPDATA%\ElCarriel\Respaldos`. La retención es manual. Política de conservación y segunda ubicación independiente del disco local: [PENDIENTE: confirmar valor].

## Ensayar una restauración sin abrir producción

Ejecuta el bloque anterior y selecciona el nombre exacto del respaldo. Requiere Python en el equipo de soporte. El procedimiento crea una carpeta nueva y consulta únicamente la copia restaurada.

```powershell
$archivo = Read-Host 'Nombre del respaldo con extensión .db'
if ($archivo -notmatch '^inventario_sistemas-\d{8}T\d{12}Z\.db$') { throw 'Nombre de respaldo inválido' }
$origen = Join-Path $config.backups $archivo
$carpeta = Join-Path $env:TEMP ("ElCarriel-Restauracion-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $carpeta -ErrorAction Stop
$copia = Join-Path $carpeta 'inventario_sistemas.db'
Copy-Item -LiteralPath $origen -Destination $copia -ErrorAction Stop
if ((Get-FileHash -LiteralPath $origen).Hash -ne (Get-FileHash -LiteralPath $copia).Hash) { throw 'Copia diferente' }
@'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

uri = Path(sys.argv[1]).as_uri() + "?mode=ro"
with closing(sqlite3.connect(uri, uri=True)) as db:
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise SystemExit("Integridad incorrecta")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise SystemExit("Referencias invalidas")
    for table in ("assets", "assignments", "loans", "history_events"):
        print(table, db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
'@ | python - $copia
if ($LASTEXITCODE -ne 0) { throw 'Falló la validación del respaldo' }
```

Contrasta los recuentos con el corte elegido. Para localizar la última actividad en la copia, usa un cliente SQLite de solo lectura.

```sql
SELECT recorded_at_utc, module, event_type, entity_code_snapshot
FROM history_events
ORDER BY recorded_at_utc DESC, event_id DESC
LIMIT 10;
```

## Recuperar el servicio tras un fallo confirmado

1. Identifica el último corte válido anterior al incidente. Documenta qué movimientos posteriores podrían faltar y acuerda el punto de recuperación.
2. Detén las escrituras, cierra las instancias de la aplicación y pausa la tarea de respaldo durante la intervención. Verifica que ningún proceso mantenga conexiones.
3. Conserva en una carpeta de recuperación la base afectada y sus archivos asociados si existen (`-wal`, `-shm`, `-journal`). Mantén ese conjunto separado de la copia validada.
4. Con el destino libre de archivos residuales, coloca una copia del respaldo validado en la ruta `database` de la configuración. Conserva el respaldo fuente. Verifica permisos y compatibilidad de la versión.
5. Comprueba el arranque, los últimos eventos y las operaciones pendientes. Si hay discrepancias, detén las escrituras y conserva ambos conjuntos para análisis. Reconcilia los movimientos posteriores antes de habilitar el uso normal.
6. Reactiva la tarea, verifica una copia posterior y registra el resultado del ensayo. Protege los archivos temporales con los mismos controles de acceso que los originales.

## Diagnóstico por síntoma

| Síntoma | Evidencia y actuación |
| --- | --- |
| Falla el arranque | Comprueba que el JSON se pueda leer y que `database` apunte al archivo absoluto existente `inventario_sistemas.db`. Verifica permisos sobre su directorio y el paquete completo. |
| Base ocupada o ficha modificada | Identifica otros procesos con escrituras. Actualiza la consulta y comprueba Historial antes de repetir el intento. Evita borrar archivos auxiliares de una base en uso. |
| Falta un aviso de Windows | Consulta `loans` y, si existe, `notification_delivery`. La clave es préstamo y fecha prevista. El resultado de fallo permite reintentar al iniciar. Un intento detenido en `Intentando` requiere diagnóstico. |
| Falla la generación de PDF o Excel | Revisa permisos, archivo bloqueado, logo y dependencias del paquete. Comprueba ReportLab y XlsxWriter en el entorno de compilación. |
| Ollama tarda o rechaza la solicitud | Verifica `ollama list`, el puerto local y el modelo. Prueba el informe manual para aislar el fallo del transporte. |
| Falta un respaldo | Revisa cuenta, ejecución anterior, acción de la tarea, espacio libre, rutas y permisos. Un temporal incompleto no constituye una copia validada. |

La aplicación usa `logging.exception` en varios manejadores. No se identificó un archivo de log persistente configurado por el proyecto. Recoge el resultado del Programador de tareas y, si está habilitado, su historial. Reproduce errores de interfaz en un entorno aislado siguiendo [Instalación](instalacion-despliegue.md). Excluye de los tickets las bases, nombres personales y datos de inventario innecesarios.
