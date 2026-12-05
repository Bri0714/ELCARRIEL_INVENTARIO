# Historial: integración de Asignaciones y Préstamos

Entrega de la etapa 3, validada el 5 de diciembre de 2026. Continúa la [integración de Activos](integracion_activos.md) y conserva el núcleo por capas. No incorpora todavía la pantalla de consulta de Historial.

## Alcance y arquitectura

`services/operation_history_service.py` coordina los eventos de asignaciones y préstamos. Reutiliza la transacción y la identidad Windows de `AssetHistoryService` mediante composición, y delega la persistencia a `HistoryWriter`. Los repositorios operativos mantienen sus reglas y ejecutan la operación, sus efectos en Inventario y sus eventos dentro de la misma conexión y transacción SQLite.

Los contratos y controladores reciben un `operation_id` opcional. Las vistas conservan ese identificador durante el reintento del mismo formulario y lo transmiten hasta el repositorio. Se reutiliza `AssetRequest`, con el alias local `OperationRequest`. Los comentarios `fix` señalan los ajustes de integración y tratamiento de errores. Se conservan los controles Flet, estilos, distribución y paginación.

No se modifica `database.py`, `models.py`, la migración V1, sus restricciones ni los servicios existentes de Activos. Una prueba anterior de baja parcial se actualiza: ahora existe un evento de creación de asignación, pero una baja parcial sigue sin cerrarla.

## Operaciones registradas

| Acción | Evento | Información conservada |
| --- | --- | --- |
| Registrar asignación | `assignment.created` | Ficha completa, activo, responsable, cantidad y fecha de asignación. |
| Devolver asignación | `assignment.returned` | Valores anteriores y posteriores, fecha de cierre. |
| Cancelar asignación | `assignment.cancelled` | Valores anteriores y posteriores; se distingue de una devolución. |
| Registrar préstamo | `loan.created` | Ficha completa, responsable, persona que entrega, cantidad, condición y fechas. |
| Editar o prorrogar préstamo | `loan.edited` | Valores anteriores y posteriores y motivo de edición. |
| Recibir préstamo | `loan.returned` | Condición de retorno, fecha de devolución y observaciones. |
| Detectar vencimiento | `loan.overdue` | Transición de Activo a Vencido, actor Sistema y fecha efectiva. |
| Cambiar Inventario como efecto de estas acciones | `asset.updated_by_assignment` / `asset.updated_by_loan` | Valores reales anteriores y posteriores, incluidos los efectos de los disparadores existentes. |

Los efectos del activo se registran solo si cambió su ficha. Asignar o prestar no reduce la cantidad física: los eventos de estas operaciones no inventan bajas de existencias. La devolución y la cancelación conservan sus reglas actuales de disponibilidad. La baja total de Activos continúa registrando `assignment.closed_by_retirement` dentro de la operación de baja, sin duplicar eventos por este nuevo servicio.

## Atomicidad y reintentos

1. Se valida la identidad Windows, el contenido y el identificador de la solicitud.
2. Se abre una transacción de escritura con claves foráneas y espera por bloqueo de 250 ms.
3. Si esa misma solicitud ya terminó, se devuelve su resultado guardado sin repetirla. Reutilizar su identificador con otro contenido produce un conflicto claro.
4. Se comprueban las reglas vigentes y se ejecuta el cambio de negocio.
5. Se registran los eventos y los cambios reales del activo; solo entonces se confirma todo.

Un fallo de negocio, auditoría o confirmación de la transacción revierte todos sus cambios. Las vistas conservan los campos y la confirmación necesaria para reintentar. Después del éxito se mantiene la limpieza de formularios y se evita repetir la operación desde un clic encolado en los diálogos.

El identificador de la vista vive en memoria. No deduplica formularios nuevos intencionalmente iguales ni sobrevive al reinicio de la aplicación. Los consumidores externos del repositorio deben conservar su propio identificador si necesitan reintentar tras una interrupción.

## Vencimientos

Se conserva la regla existente: la fecha prevista de devolución es válida durante todo ese día. A partir del día siguiente, las consultas y operaciones del módulo detectan los préstamos aún Activos y los pasan a Vencido. Las notificaciones siguen usando este mismo flujo.

La transición y su evento se guardan juntos. La consulta sin vencimientos pendientes usa una transacción de lectura y no requiere el bloqueo de escritura. Cuando hay pendientes, se vuelve a comprobar su estado dentro de la transacción de escritura; así dos consultas concurrentes no registran dos veces el mismo vencimiento.

Se procesan lotes de hasta 500 eventos dentro de una sola transacción, respetando el límite del núcleo. La fecha efectiva es el día posterior al plazo; la fecha técnica de registro indica cuándo se detectó. Una prórroga puede devolver el préstamo a Activo; si se supera el nuevo plazo, corresponde un nuevo evento de vencimiento.

Editar directamente la fecha a un día pasado queda reflejado en `loan.edited`, incluido el estado resultante, sin agregar después otro evento de vencimiento para esa misma transición. No se añade un servicio de Windows, un temporizador ni ejecución mientras la aplicación está cerrada.

## Activación sobre datos existentes

`main.py` prepara primero Historial de Activos y luego ejecuta `initialize_operation_history()`. Para las asignaciones y préstamos que aún no tienen eventos se registra `entity.initial_snapshot`, con origen `initial_snapshot` y actor Sistema. Es una fotografía del estado observado, no la reconstrucción de altas o devoluciones antiguas.

La captura es idempotente y conserva filas de negocio, estructuras y eventos anteriores. Si falla, no se habilita la aplicación con una preparación incompleta. No se necesitan tablas adicionales ni cambios en V1.

El ensayo sobre una copia consistente de la base local comprobó:

- 165 activos, 85 asignaciones y 1 préstamo conservados, campo por campo.
- 165 eventos existentes intactos; 86 fotografías iniciales nuevas, sin operaciones ficticias.
- Segunda activación sin eventos adicionales.
- `integrity_check = ok` y ninguna infracción de claves foráneas.
- Activación inicial de la copia: aproximadamente 70 ms, incluida la comprobación de Activos.

La base real se abrió exclusivamente en modo lectura para crear la copia. Las pruebas funcionales usaron datos sintéticos separados.

## Validación funcional, seguridad e integridad

La batería completa aprobó **128 pruebas**: las 85 anteriores, con la expectativa indicada de baja parcial, y 43 nuevas. Incluye:

- Asignación total y parcial, devolución, cancelación y conservación de cantidades/disponibilidad.
- Préstamos múltiples, creación, edición, cambio de activo, prórroga y devolución.
- Bloqueos por asignación, reparación, baja o condición no verificada; confirmación de estado Regular.
- Vencimiento al día siguiente, vencimiento después de una prórroga y desaparición de la notificación al devolver.
- Solicitudes repetidas y concurrentes, conflictos de identificador y actualización de tablas sin duplicados.
- Inyección de fallos al escribir eventos, en efectos secundarios y en el commit: sin cambios parciales.
- Base ocupada, identidad Windows ausente, identificadores inválidos y cadenas SQL tratadas como datos.
- Captura inicial repetida, fallo de captura y más de un lote de vencimientos.
- Cinco flujos de vistas reales ejecutados sin ventana: registros, edición, confirmación de devolución, respuesta perdida después del commit y reintento.

Estos flujos prueban los manejadores de Flet y los repositorios juntos; no sustituyen una prueba visual con interacción nativa de Windows. No se afirma que se haya automatizado esa interacción en esta entrega.

Repetir desde la raíz del proyecto, con el entorno virtual activo:

```powershell
python -B -m unittest discover -s tests -v
```

## Rendimiento

Mediciones de repositorios en este equipo, bases temporales, 2 iteraciones de calentamiento y 30 muestras por operación. No incluyen el dibujo de la ventana. La referencia anterior se cargó leyendo únicamente sus archivos, sin ejecutar Git ni usar su base real.

Resultados de la segunda ejecución con 10.000 eventos previos:

| Operación | Mediana | Percentil 95 |
| --- | ---: | ---: |
| Crear asignación | 16,06 ms | 19,62 ms |
| Cerrar asignación | 17,10 ms | 19,88 ms |
| Crear préstamo | 16,28 ms | 21,86 ms |
| Editar préstamo | 15,14 ms | 19,12 ms |
| Devolver préstamo | 16,77 ms | 19,54 ms |
| Actualizar asignaciones, hasta 64 registros | 3,85 ms | 5,20 ms |
| Actualizar préstamos, hasta 64 registros | 2,55 ms | 3,62 ms |
| Comprobar captura inicial ya realizada | 2,11 ms | 3,02 ms |

La auditoría añade trabajo de escritura: la primera comparación sin volumen adicional situó las medianas anteriores alrededor de 10–11 ms y las integradas alrededor de 14–15 ms. No se presenta como coste cero.

La primera ejecución con 10.000 eventos presentó picos, incluido un máximo de 650 ms al crear un préstamo; no se reprodujeron en la segunda ejecución, cuyo máximo para esa operación fue 24 ms. La medición no permite atribuir esos picos a una causa concreta ni garantizar ausencia de latencia ocasional.

El procesamiento inicial de 500 préstamos vencidos tardó aproximadamente 178 ms; 2.000 vencimientos simultáneos tardaron 723 ms. Las recargas posteriores con 2.000 registros tuvieron mediana de 29 ms y percentil 95 de 51 ms, sin eventos duplicados. Un vencimiento masivo sí requiere trabajo inicial; esta etapa conserva el flujo actual y no introduce un procesador en segundo plano.

Repetir exclusivamente con datos sintéticos:

```powershell
python -B -m tests.benchmark_operation_history --output "$env:TEMP\historial_operaciones_rendimiento.json"
```

Opcionalmente, `--baseline RUTA` permite comparar con una copia del código anterior que tenga ambos repositorios. No usar la misma versión instalada como si fuera una referencia anterior.

## Revisión y siguiente etapa

El trabajo corresponde a `feat/historial-asignaciones-prestamos`. El commit, push y PR los realiza manualmente el usuario tras revisar el diff y los resultados. No se cambia de rama ni se ejecutan esos comandos automáticamente.

La siguiente entrega será la consulta de Historial: filtros, detalle de los valores anteriores/posteriores y presentación de las relaciones entre operaciones y activos. No se habilita eliminación física de activos o eventos desde esta integración.
