# EL CARRIEL para Windows
Compila con el entorno virtual activo y PyInstaller instalado:
` .\scripts\build_windows_production.ps1 -Version 1.1.0 `.

Para la primera instalación, usa PowerShell y ejecuta
` .\scripts\install_windows_production.ps1 -Version 1.1.0 -Database <ruta absoluta de la base oficial> `.
El instalador guarda la ruta de la base en el perfil local de Windows, hace un respaldo antes de habilitar el acceso directo y registra una tarea diaria a las 18:00 para la cuenta de instalación. El Programador de tareas registra el resultado. La carpeta de respaldos se puede elegir con `-Backups`. Las copias se conservan hasta revisarlas y retirarlas deliberadamente.

Para restaurar, copia un respaldo a una carpeta de prueba, valida su integridad y confirma los datos antes de cambiar cualquier configuración o reemplazar la base oficial con la aplicación cerrada.

Para una actualización, compila una versión nueva, respalda y verifica la base, instala el paquete completo en una carpeta nueva y verifica su arranque antes de reorientar la tarea y los accesos. Conserva la versión anterior para volver a ella si es compatible con la base. La configuración y los respaldos quedan fuera de las carpetas de versión.

