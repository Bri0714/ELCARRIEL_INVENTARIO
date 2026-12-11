# Piloto de escritorio para Windows

Este paquete usa la copia local de `%LOCALAPPDATA%\ElCarriel\Piloto\datos\inventario_sistemas.db`. El ejecutable se instala por versión en `%LOCALAPPDATA%\ElCarriel\Piloto\versiones`. En desarrollo se conserva la ruta `data\inventario_sistemas.db` si no se define `ELCARRIEL_DATA_DIR`.

## Compilar

En Windows, con el entorno virtual del proyecto activo y las dependencias de ejecución instaladas:

```powershell
python -m pip install pyinstaller==6.22.3
.\scripts\build_windows_pilot.ps1 -Version 1.0.0
```

Distribuye la carpeta completa `EL-CARRIEL-Piloto` que se genera en `build\windows-pilot\1.0.0\dist`. El ejecutable requiere sus archivos adyacentes. La base real, la copia del piloto y las exportaciones del usuario no forman parte del paquete.

## Instalar y actualizar

1. Crea una copia consistente con la API de respaldo de SQLite y colócala en la carpeta de datos del piloto. El programa piloto exige que esa copia exista antes de abrir.
2. Copia el paquete completo a la carpeta de su versión y abre `EL-CARRIEL-Piloto.exe`. Usa únicamente datos de prueba.
3. Para actualizar, cierra la instancia del piloto y respalda su base. Copia el paquete nuevo en otra carpeta de versión y abre el nuevo ejecutable. Ambas versiones apuntan a la misma carpeta de datos. Conserva el paquete anterior y comprueba compatibilidad de esquema antes de usarlo para retroceder.
4. Para el asistente, instala Ollama en el mismo PC y descarga `qwen3:4b`. Configura Ollama para ejecución local. El modelo y el servicio son dependencias independientes del paquete. Si Ollama no está disponible, el reporte manual sigue disponible.

Una instalación en otro PC puede usar su propia SQLite local restaurada desde una copia autorizada. Para uso simultáneo con un inventario único, se debe diseñar un servicio central. Evita montar el archivo SQLite activo como carpeta de red o sincronizarlo entre instalaciones.
