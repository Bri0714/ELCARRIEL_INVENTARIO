# Instalación y despliegue en Windows

Guía para Sistemas · Versión de escritorio 1.1.0 · Referencia `897d538`. Ejecuta los comandos desde la raíz del repositorio con PowerShell. Usa una sesión de desarrollo separada de producción.

## 1. Preparar un entorno aislado

[pyproject.toml](../pyproject.toml) requiere Python 3.12 o superior. La compilación de referencia usó Python 3.13. Se necesitan Windows con sesión gráfica, el cliente de escritorio Flet, PowerShell y acceso al Programador de tareas para instalar producción.

[requirements.txt](../requirements.txt) incluye una referencia absoluta a la máquina de desarrollo. El siguiente procedimiento excluye esa línea en una lista temporal e instala XlsxWriter, usado por ambas exportaciones. El paquete del proyecto declara únicamente `controllers` en setuptools, por lo que se ejecuta desde el árbol fuente completo.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
$lista = New-TemporaryFile
Get-Content .\requirements.txt | Where-Object { $_ -notmatch '^inventario-sistemas @ file:' } | Set-Content -Encoding ascii -LiteralPath $lista.FullName
python -m pip install -r $lista.FullName
python -m pip install xlsxwriter pyinstaller==6.22.3
python -m pip check
python -c "import flet, flet_datatable2, reportlab, xlsxwriter, sqlite3; print(sqlite3.sqlite_version)"
```

Flet, su CLI y los componentes de escritorio figuran en versión 1.0.4. ReportLab admite la serie 4 desde 4.4. La versión exacta de XlsxWriter para compilaciones reproducibles queda [PENDIENTE: confirmar valor].

## 2. Separar rutas y probar el código

| Entrada | Configuración efectiva |
| --- | --- |
| `main.py` | [database.py](../database.py) lee `ELCARRIEL_DATA_DIR`. En desarrollo, sin esa variable, usa `data/inventario_sistemas.db` del repositorio. |
| `pilot_windows.py` | Fuerza la copia en `%LOCALAPPDATA%\ElCarriel\Piloto\datos`. Véase [Piloto](piloto_windows.md). |
| `production_windows.py` | Lee `%LOCALAPPDATA%\ElCarriel\Produccion\config.json`. La clave `database` indica el archivo existente y `backups` el directorio de copias. |
| `SystemRoot` | Localiza Windows PowerShell para el adaptador de notificaciones. |
| `OLLAMA_NO_CLOUD` | Configuración del servicio Ollama. El proyecto recomienda el valor `1` y reiniciar el servicio. |

El repositorio carece de una plantilla `.env.example` y el arranque lee el entorno del proceso. **La ruta de desarrollo por defecto puede coincidir con la base oficial de este PC.** Define siempre el directorio temporal antes de importar la aplicación.

```powershell
$env:ELCARRIEL_DATA_DIR = Join-Path $env:TEMP ("ElCarriel-QA-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $env:ELCARRIEL_DATA_DIR
python -m unittest discover -s tests
python main.py
```

Comprueba el arranque, registra datos ficticios y valida altas, cambios de disponibilidad, auditoría y exportaciones. Cierra la sesión de PowerShell al terminar. Para probar el chat, instala Ollama en el mismo PC y prepara el modelo según la [guía local](reportes/asistente_local.md).

```powershell
ollama pull qwen3:4b
ollama list
```

## 3. Compilar una versión

Registra el commit y revisa el estado del árbol. El [script de compilación](../scripts/build_windows_production.ps1) copia una lista explícita de carpetas y módulos. Cuando incorpores archivos raíz, dependencias dinámicas o recursos, comprueba su inclusión antes de publicar.

```powershell
git status --short --branch
git log -1 --oneline
$version = '1.1.0'
.\scripts\build_windows_production.ps1 -Version $version
Get-Item ".\build\windows-production\$version\dist\EL-CARRIEL\EL-CARRIEL.exe"
```

El parámetro exige tres números separados por puntos. Una carpeta de compilación existente bloquea la repetición. Distribuye la carpeta completa `EL-CARRIEL` con sus dependencias. El valor `1.0.0` del manifiesto Python y la versión del ejecutable son independientes. El script toma la versión del argumento.

## 4. Primera instalación

Usa exclusivamente un perfil nuevo o sin configuración previa. Prepara y valida la base con el nombre `inventario_sistemas.db`. La siguiente orden solicita la ruta absoluta del archivo ya aprobado.

```powershell
$database = Read-Host 'Ruta absoluta de la base validada'
.\scripts\install_windows_production.ps1 -Version $version -Database $database
```

El [instalador](../scripts/install_windows_production.ps1) copia el paquete bajo `%LOCALAPPDATA%\ElCarriel\Produccion\versiones`, escribe la configuración, ejecuta un respaldo inicial, crea la tarea diaria y genera el acceso de escritorio. El argumento opcional `-Backups` admite una carpeta absoluta distinta de la carpeta de datos. Una interrupción puede dejar archivos y configuración antes de crear la tarea. Revisa cada etapa antes de reintentar.

## 5. Actualizar una instalación existente

1. Construye la nueva versión desde el commit aprobado. Ensaya la migración y el retorno a la versión anterior en un perfil de prueba con una copia aislada. El ejecutable de producción toma su ruta de la configuración del perfil aunque exista una variable de desarrollo.
2. Cierra la aplicación, verifica el respaldo previo y conserva el paquete anterior. Copia la distribución completa a otra carpeta de versión. El instalador inicial rechaza una configuración existente.
3. Confirma las rutas de datos y copias. Abre la versión nueva, valida los recuentos y una consulta de Historial. Reorienta los accesos y la acción de la tarea al nuevo ejecutable conservando `--backup`.
4. Verifica el resultado de la tarea y la restauración según [Operación](operacion-troubleshooting.md). Registra versión, commit, fecha y resultado de las comprobaciones.
5. Si falla el despliegue, comprueba compatibilidad del esquema antes de volver al binario anterior. Reconcilia las escrituras posteriores al respaldo antes de sustituir datos.
