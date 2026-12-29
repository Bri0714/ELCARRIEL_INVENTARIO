# Referencia técnica de EL CARRIEL

Escritorio 1.1.0 · Código `897d538`. Los contratos son llamadas Python locales. La única ruta HTTP del asistente corresponde al servicio externo local Ollama. En los módulos revisados no se publican endpoints de negocio ni webhooks.

## Esquema SQLite

Fuentes de autoridad: [esquema operativo](../database.py), [migración de Historial](../migrations/history_v1.py) y [entrega de avisos](../services/notification_service.py).

```mermaid
erDiagram
    assets ||--o{ assignments : asignaciones
    assets ||--o{ loans : prestamos
    loans ||--o{ notification_delivery : intentos
    assets ||--o{ history_events : movimientos
    assignments o|--o{ history_events : referencia
    loans o|--o{ history_events : referencia
    history_operations ||--|{ history_events : agrupa
```

| Tabla | Claves y campos | Restricciones relevantes |
| --- | --- | --- |
| `assets` | `id`, `codigo`, `categoria`, `descripcion`, `marca`, `modelo`, `serial`, `cantidad`, `unidad`, `estado`, `disponibilidad`, `disponibilidad_previa` | Código único. Cantidad almacenada mayor o igual a cero. La entrada requiere cantidad positiva. `ubicacion`, `responsable`, `observaciones`, `fecha_registro`, `causa_baja`, `detalle_baja`, `fecha_baja` y `motivo_edicion` completan la ficha. |
| `assignments` | `id`, `codigo`, `asset_id`, `responsable`, `ubicacion`, `cantidad`, `observaciones`, `fecha_asignacion`, `estado`, `fecha_cierre` | Código único, responsable con contenido, cantidad entera positiva. Solo Activa tiene cierre nulo. Los cierres admitidos son Devuelta, Cancelada y Cerrada por baja. |
| `loans` | `id`, `codigo`, `asset_id`, `responsable`, `persona_entrega`, `cantidad`, `estado_equipo_salida`, `estado_equipo_retorno`, `fecha_prestamo`, `fecha_vencimiento`, `fecha_devolucion`, `estado`, `observaciones`, `motivo_edicion` | Activo y Vencido conservan retorno nulo. Entregado exige fecha de devolución. El código es único. |
| `notification_delivery` | Clave compuesta `loan_id`, `due`. Campos `attempted_at`, `result` | Se crea al reservar el envío. Una base sin intentos puede carecer de esta tabla. |
| `history_schema_migrations` | `version`, `checksum`, `installed_at_utc` | Una entrada por versión de esquema de auditoría. |
| `history_operations` | `operation_id`, `correlation_id`, `operation_type`, `actor_kind`, `actor_id`, `actor_label`, `actor_source`, `origin`, `recorded_at_utc`, `request_digest`, `payload_digest`, `event_count` | Entre 1 y 1000 eventos. Origen `manual`, `automatic` o `initial_snapshot`. |
| `history_events` | `event_id`, `operation_id`, `sequence`, `actor_id`, `module`, `event_type`, `entity_kind`, `asset_id`, `assignment_id`, `loan_id`, `entity_code_snapshot` | Par operación y secuencia único. Referencia obligatoria al activo. `before_json` es opcional, `after_json` obligatorio. Guarda además fecha UTC, `effective_on`, motivo, `quantity_delta` y `payload_version`. |

Los índices operativos cubren categoría y combinaciones de activo con estado. Historial indexa fecha, actor, entidades, código, módulo y tipo de evento. [history_connection.py](../repositories/history_connection.py) activa claves foráneas y disparadores recursivos por conexión. Las lecturas de Historial usan `mode=ro` y `query_only`. La conexión general de `database.py` tiene configuración propia. Verifica las claves foráneas en cada nueva ruta de escritura.

## Contratos por componente

| Componente | Operación y entradas | Efecto |
| --- | --- | --- |
| [AssetController](../controllers/asset_controller.py) | `registrar` recibe categoría, descripción, cantidad, unidad, estado, disponibilidad y datos de ficha | Valida el formulario y delega el alta. `listar` devuelve el inventario. |
| [AssetActions](../services/asset_actions.py) | `consultar`, `editar`, `retirar` reciben la identidad y, al modificar, el estado consultado | Detecta cambios concurrentes. Editar exige motivo. Retirar exige causa, detalle y cantidad. |
| [AssignmentController](../controllers/assignment_controller.py) | `registrar(asset_id, responsable, ubicacion, cantidad, fecha, observaciones, *, operation_id=None)` y `cerrar(assignment_id, estado, *, operation_id=None)` | Registra custodia o cierre. La entrega admite fechas hasta hoy. |
| [LoanController](../controllers/loan_controller.py) | `registrar`, `editar`, `devolver`, `listar` | Valida cantidad, condición, responsables, fechas y confirmación de Regular. Una prórroga necesita motivo. La devolución registra la condición de retorno. |
| [NotificationService](../services/notification_service.py) | `pending()`, `startup()` | Actualiza vencimientos mediante préstamos y consulta pendientes. Al iniciar, intenta el aviso de Windows por préstamo y fecha. |
| [HistoryController](../controllers/history_controller.py) | `filters`, `list_events`, `get_event` | Filtra por módulo, acción, código, actor y fechas. Consulta páginas y detalle con valores anteriores y posteriores. |
| [ReportController](../controllers/report_controller.py) | `ask(question, previous)`, `preview_manual(source, start, end, search, code, state, group)`, `export_pdf(preview)` | Reutiliza el resultado para producir bytes PDF. La consulta conversacional limita el conjunto a 1000 registros. |

### Existencias y transiciones

- Los disparadores `asignacion_completa` y `asignacion_cerrada` gestionan la disponibilidad cuando se ocupa el total y al devolver o cancelar. Una asignación parcial puede coexistir con saldo libre.
- [Préstamos](../repositories/sqlite_loan_repository.py) conserva la disponibilidad previa al prestar. El vencimiento se aplica cuando `fecha_vencimiento` es anterior al día actual. La devolución del último préstamo abierto restaura la disponibilidad previa y registra el estado físico.
- Para la baja parcial, las unidades libres son el total menos las asignaciones activas y los préstamos activos o vencidos. Una baja total puede cerrar asignaciones. Las unidades prestadas requieren resolver el préstamo.
- [HistoryWriter](../services/history_service.py) valida la operación, las entidades y los eventos. Conserva `operation_id` al reintentar la misma solicitud. Una intención distinta requiere otra identidad.

### Contrato de Ollama

[OllamaReportClient.propose](../services/ollama_report_client.py) usa `POST http://127.0.0.1:11434/api/chat` con `Content-Type: application/json` y tiempo de espera de conexión de 90 segundos. El cuerpo contiene `model` igual a `qwen3:4b`, mensajes de sistema y usuario, `format` con esquema, `stream=false`, `think=false` y opciones de temperatura 0, contexto 4096 y predicción 512.

La respuesta debe identificar el modelo solicitado, incluir `done=true` y contener JSON en `message.content`. Un final por límite de longitud se rechaza. [El repositorio de informes](../repositories/conversation_report_repository.py) selecciona expresiones del catálogo permitido y parametriza valores. Las filas se procesan en el equipo.

| Fallo | Tratamiento |
| --- | --- |
| Validación o conflicto de Historial | Revisar entradas, estado actual e identidad de solicitud antes de reintentar. |
| `HistoryBusyError`, `HistoryStorageError`, `HistorySchemaError` | Distinguir bloqueo, fallo de almacenamiento e incompatibilidad del esquema. Véase [Operación](operacion-troubleshooting.md). |
| HTTP 404 de Ollama | El adaptador solicita instalar el modelo. Comprobar servicio y modelo. |
| Otro estado distinto de 200, tiempo agotado o JSON inválido | `OllamaReportError` con mensaje recuperable. La consulta manual permanece disponible. |
