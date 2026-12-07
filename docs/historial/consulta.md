# Consulta de Historial

Abre **Historial** en el menú lateral. Puedes filtrar por módulo, acción, código exacto, usuario Windows y fecha de registro en hora de Colombia. El último día del intervalo se incluye completo. Al buscar un código de activo se muestran también sus asignaciones y préstamos relacionados.

Usa las flechas debajo de la tabla para recorrer páginas de 25 eventos. Desplaza la tabla a la derecha para acceder a **Ver detalle**. El detalle compara los valores anteriores y posteriores y permite abrir el historial del activo o los eventos de la misma operación. La descripción de la referencia corresponde a la ficha actual. Las fotografías iniciales se identifican por separado.

La consulta abre SQLite en modo de solo lectura y no cambia el esquema. El menú incorpora Historial como última opción. La consulta se ejecuta fuera del hilo de interfaz y carga los valores completos al abrir el detalle.

## Validación

Las pruebas automatizadas usan bases temporales. En Windows se comprobó la apertura de Historial, el detalle antes/después y el paso a la segunda página con datos sintéticos.

Con 100.000 eventos, en 40 muestras, la primera página tardó 3,34 ms de mediana, el detalle 3,25 ms y un intervalo que incluía todos los eventos 57,50 ms. Construir las 25 filas Flet tardó 17,52 ms de mediana, sin medir el dibujo de Windows.

```powershell
python -B -m unittest discover -s tests -v
python -B -m tests.benchmark_history_browse --output "$env:TEMP\historial_consulta.json"
```
