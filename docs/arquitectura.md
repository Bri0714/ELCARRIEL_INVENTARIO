# Arquitectura de EL CARRIEL

Inventario de Sistemas · Escritorio Windows 1.1.0 · Base de revisión `897d538`.

Este documento explica las dependencias y los límites de las operaciones. Para reproducir el entorno consulta [Instalación](instalacion-despliegue.md). Para cambios de datos consulta [Contratos y esquema](referencia-tecnica.md) y para incidentes, [Operación](operacion-troubleshooting.md).

## Componentes y límites

```mermaid
flowchart LR
    P[production_windows.py] -->|inicio normal| M[main.py]
    P -->|--backup| B[create_backup]
    M --> S[InventoryShell y vistas Flet]
    S --> C[Controladores]
    S --> A[AssetActions]
    S --> N[NotificationService]
    C --> R[Repositorios SQLite]
    A --> D[(SQLite local)]
    R --> D
    R --> H[Servicios de Historial]
    A --> H
    H --> D
    N --> R
    N --> W[Notificaciones de Windows]
    C --> Q[ConversationReportService]
    Q --> O[Ollama local]
    Q --> R
    C --> F[PDF con ReportLab]
    S --> X[Excel con XlsxWriter]
    D -->|lectura| B
    B --> T[(Respaldo verificado)]
```

[main.py](../main.py) ensambla la aplicación. Prepara el esquema operativo, inicializa Historial para activos y luego para operaciones, construye los controladores y monta [InventoryShell](../views/shell.py). Si falla la inicialización controlada, presenta el error y termina la construcción antes de habilitar el formulario. La comprobación de avisos se lanza en segundo plano.

La interfaz sigue MVC por capas. Los modelos de dominio están en [models.py](../models.py) y los de auditoría en [history_models.py](../history_models.py). Las vistas recogen entradas y gestionan el estado visual. Los controladores normalizan solicitudes y delegan la persistencia. Hay dos rutas que conviene considerar al extender el sistema.

- Registrar activo e Inventario comparten controlador. El diálogo de edición y baja llama directamente a [AssetActions](../services/asset_actions.py).
- Asignaciones y Préstamos tienen repositorios propios. Notificaciones consulta vencimientos mediante el servicio de préstamos. Historial tiene un controlador de consulta independiente. El asistente y el informe manual comparten la generación de PDF.

## Flujo de una escritura auditada

```mermaid
sequenceDiagram
    participant V as Vista
    participant C as Controlador
    participant R as Repositorio
    participant D as SQLite
    participant H as Historial
    V->>C: Solicitud y operation_id
    C->>R: Datos validados
    R->>D: Iniciar transacción y consultar estado
    R->>H: Comprobar identidad del intento
    alt Reintento equivalente ya registrado
        R-->>C: Recuperar resultado sin repetir el movimiento
    else Operación nueva
        R->>D: Modificar operación y activo
        R->>H: Registrar cambios con la misma conexión
        H->>D: Insertar operación y eventos
        alt Escritura completa
            R->>D: COMMIT
        else Error antes de confirmar
            R->>D: ROLLBACK
        end
    end
```

El propietario de la transacción controla la confirmación. El escritor de Historial exige una transacción activa con claves foráneas habilitadas. Una misma operación puede explicar varios cambios, por ejemplo una baja total y el cierre de asignaciones. El origen `initial_snapshot` identifica el estado observado al activar la integración. Los movimientos anteriores a esa fecha no pueden reconstruirse a partir de esa captura.

## Decisiones técnicas observadas

| Decisión | Fundamento y consecuencia |
| --- | --- |
| ADR-01 · Base SQLite separada del paquete | La configuración del perfil apunta al archivo oficial. Una actualización puede conservar los datos. La ruta debe validarse antes de arrancar. |
| ADR-02 · Auditoría en la transacción de negocio | Evita confirmar movimientos sin sus eventos. Una incompatibilidad de Historial puede impedir una escritura legítima. |
| ADR-03 · Vencimiento evaluado al consultar | El repositorio procesa préstamos activos con fecha límite anterior al día actual. El contador puede detectar un plazo vencido antes de que se persista la transición. |
| ADR-04 · Interpretación local con fuentes autorizadas | Ollama propone una estructura. La aplicación valida campos, filtros y fechas, consulta SQLite y genera el PDF. El informe manual permite operar sin el modelo. |
| ADR-05 · Copia programada independiente | El Programador de tareas usa el ejecutable con `--backup`. Cada actualización debe revisar la ruta de esa tarea además del acceso a la interfaz. |

Estas decisiones describen el comportamiento del código revisado. Para ampliar el diseño consulta [integración de activos](historial/integracion_activos.md), [operaciones](historial/integracion_operaciones.md) y [asistente local](reportes/asistente_local.md).
