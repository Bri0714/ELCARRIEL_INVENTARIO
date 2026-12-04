# Historial: integración con Activos

Etapa 2. Las altas, ediciones y bajas de Activos guardan su información y sus eventos en una única transacción SQLite. Una baja total registra además cada asignación que cierra. Si falla la operación, cualquier evento o el commit, se revierte todo.

## Alcance y componentes

- `services/asset_history_service.py`: conexión transaccional, captura inicial, contexto del operador, instantáneas y escritura de eventos.
- `services/asset_request_service.py`: token del intento de guardado del formulario.
- `repositories/sqlite_asset_repository.py`: integra altas y el método público de actualización.
- `services/asset_actions.py`: integra edición con motivo, bajas parciales y totales y sus cierres de asignaciones.
- `controllers/asset_controller.py` y el contrato `repositories/asset_repository.py`: aceptan `operation_id` opcional sin romper llamadas posicionales existentes.
- Los manejadores de registro, edición y baja conservan el token en caso de error y muestran errores controlados. Se mantienen los mismos controles Flet, tamaños, distribución y estilos.
- `main.py`: prepara Historial después del esquema operativo y antes de habilitar formularios.

El esquema V1 y su huella no cambian. No se modifican los repositorios de Asignaciones o Préstamos, las reglas de disponibilidad, la cantidad total por asignación, el menú, las notificaciones ni los listados. La interfaz de Historial y la integración independiente de Asignaciones y Préstamos corresponden a etapas posteriores.

## Registro de eventos

| Acción | Evento | Información |
| --- | --- | --- |
| Registrar | `asset.created` | Código generado, ficha final y cantidad incorporada. |
| Editar | `asset.edited` | Ficha anterior y posterior; motivo cuando se usa la acción de edición. |
| Baja parcial | `asset.retired_partial` | Cantidad anterior, final y retirada, causa, detalle y fecha. |
| Baja total | `asset.retired_total` | Cantidad final cero, disponibilidad Dado de baja y motivo. |
| Cierre por baja total | `assignment.closed_by_retirement` | Asignación anterior y posterior, estado Cerrada por baja y fecha de cierre. |

Los cierres comparten operación, correlación, cuenta Windows y momento del registro con la baja que los causó. La lectura posterior al cambio captura el resultado real de los disparadores de SQLite. No se generan eventos para una edición que no cambie ningún campo.

La cuenta se obtiene mediante la API de Windows, no desde un campo editable. Las fechas del evento se registran en UTC y las fechas de negocio mantienen la fecha local usada por la aplicación. Esto identifica la cuenta técnica; no sustituye un futuro sistema de permisos o autenticación.

## Activación y conservación

Al iniciar la aplicación se ejecuta la migración idempotente existente. Los activos que todavía no tienen eventos reciben `entity.initial_snapshot`, con origen `initial_snapshot` y operador Sistema. Esta foto conserva el estado observado; no representa un alta antigua, no inventa fechas y no genera variaciones de cantidad.

La activación no cambia filas de activos, asignaciones o préstamos. Repetirla no duplica fotos. Se procesa en lotes de 500 dentro de una única transacción; cualquier fallo revierte la activación completa. Si Historial no puede prepararse, la aplicación muestra el error de inicio y no habilita registros sin auditoría.

Después de instalar esta etapa hay que cerrar y volver a abrir la aplicación para cargar el código. La captura inicial de la base empresarial se ejecutará entonces. Las pruebas no activan ni registran ejemplos sobre esa base.

## Reintentos y errores

El formulario conserva un identificador mientras reintenta el mismo contenido. El repositorio consulta primero ese identificador dentro del bloqueo de escritura. Si ya se confirmó, devuelve el resultado guardado sin repetir el cambio. Cambiar los campos genera otro identificador; después de un alta confirmada y de limpiar el formulario se inicia un nuevo intento.

Un identificador reutilizado con contenido diferente produce un conflicto y no escribe nada. Los clientes que invoquen los servicios directamente pueden pasar `operation_id`; si lo omiten, cada llamada es una solicitud nueva. El token del formulario está en memoria: no constituye deduplicación entre reinicios del programa ni detección de dos fichas distintas del mismo equipo físico.

El bloqueo de escritura espera hasta 250 ms antes de mostrar un aviso de base ocupada. Los valores SQL se parametrizan y los fallos de almacenamiento se traducen a mensajes sin SQL ni rutas internas. Se habilitan claves foráneas y disparadores recursivos solo en las conexiones de esta integración. Las reglas que impiden retirar unidades prestadas o comprometidas se conservan.

El núcleo mantiene su límite de 1.000 eventos por operación. Una operación que exceda ese límite se rechaza y revierte íntegramente; ampliarlo requiere una evolución del contrato y del esquema. No se divide una baja en transacciones parciales.

## Comprobaciones realizadas

85 pruebas automatizadas aprobadas: las 44 existentes del núcleo y 41 de integración, errores, reintentos, concurrencia, controles de entrada, integridad, regresión de préstamos/notificaciones y arranque.

Se comprobaron, entre otros:

- Fallo al insertar un evento y fallo tardío al registrar el segundo cierre de asignación.
- Fallo real de commit mediante una relación diferida inválida en una base de prueba.
- Base ocupada, operación repetida, conflicto de contenido y solicitudes simultáneas.
- Formularios desactualizados, cantidades inválidas, texto SQL tratado como datos y errores al identificar la cuenta.
- Préstamos activos y vencidos, reservas creadas después de abrir la ficha y competencia entre préstamo y baja.
- Captura inicial con más de un lote, repetición sin duplicados y rollback completo.
- Arranque del ensamblado real y manejadores reales Flet sobre una página simulada: alta, edición y baja; conservación de campos ante fallos y limpieza tras éxito.

Estas pruebas de interfaz no son una sesión visual E2E de Windows. No se midieron FPS ni se probaron notificaciones de Windows nuevas, porque esos componentes no cambian en esta etapa. La comparación estructural de todas las llamadas que construyen controles Flet en las vistas afectadas confirmó que el diseño se conserva.

Se ensayó la activación en una copia consistente de la base existente: 165 activos, 85 asignaciones y 1 préstamo. Se crearon 165 fotos iniciales únicamente en la copia, sin alterar las filas ni el esquema de las tablas operativas. `integrity_check` dio `ok` y `foreign_key_check` no encontró errores. La segunda activación no añadió eventos.

## Rendimiento medido

Mediciones locales con 30 muestras por caso, datos sintéticos y conexiones nuevas por operación. Se comparó el código anterior con la integración, incluyendo una carga de 10.000 eventos. La tabla muestra esa carga; los tiempos incluyen la escritura y confirmación en SQLite.

| Operación | Mediana anterior (ms) | Mediana integrada (ms) | P95 integrada (ms) |
| --- | ---: | ---: | ---: |
| Alta | 16,398 | 17,393 | 24,895 |
| Edición | 14,655 | 16,805 | 22,357 |
| Baja parcial | 13,877 | 17,643 | 25,166 |
| Baja total y dos cierres | 15,760 | 20,360 | 29,063 |

La auditoría tiene un coste adicional de escritura; no se afirma que sea gratuito. La preparación repetida de Historial tuvo mediana 4,655 ms y P95 8,246 ms con esa carga. La captura inicial de 165 activos en la copia empresarial tardó aproximadamente 57 ms en el ensayo.

Los resultados dependen del equipo y su carga. En el conjunto completo se observaron máximos aislados de 170 ms en la integración y 358 ms en el código anterior; no son una garantía de latencia. No se repitió el ensayo general de 100.000 eventos del núcleo, cuya consulta y esquema permanecen sin cambios.

## Reproducir

Desde la raíz del proyecto y con el entorno virtual activo:

```powershell
python -B -m unittest discover -s tests -v
python -B -m tests.benchmark_asset_history --output "$env:TEMP\historial-activos-rendimiento.json"
```

Las pruebas crean sus propias bases temporales con datos sintéticos. No requieren el inventario empresarial. Las pruebas de diálogos usan el bucle de eventos de Python, que necesita la comunicación local de Windows; en un entorno que la bloquee deben ejecutarse con esa comunicación habilitada.

El parámetro opcional `--baseline RUTA` del benchmark permite comparar con un checkout anterior: lee únicamente sus archivos del repositorio de Activos y del servicio de acciones. Los resultados de rendimiento no se usan como umbrales universales de aprobación.
