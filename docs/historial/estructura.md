# Historial: organización por capas

Este documento describe la primera entrega de reorganización. La integración posterior con Activos se documenta en [integracion_activos.md](integracion_activos.md).

La etapa 3 conecta Asignaciones y Préstamos; su alcance y validación están en [integracion_operaciones.md](integracion_operaciones.md).

Esta entrega reorganiza el núcleo existente. No añade una pantalla ni conecta todavía los eventos de los módulos operativos.

```text
inventario_sistemas/
├── history_models.py
├── history_errors.py
├── repositories/
│   ├── history_repository.py
│   ├── sqlite_history_repository.py
│   └── history_connection.py
├── services/
│   ├── history_service.py
│   └── history_actor_service.py
├── migrations/
│   ├── __init__.py
│   └── history_v1.py
├── tests/
│   ├── __init__.py
│   ├── test_history.py
│   ├── test_history_structure.py
│   └── benchmark_history.py
└── docs/historial/
    ├── estructura.md
    └── validacion_estructura.md
```

## Responsabilidades

| Componente | Función |
| --- | --- |
| `history_models.py` | Operaciones, eventos, identidad, filtros y validaciones propias de Historial. Archivo separado para conservar intactas las clases operativas de `models.py`. |
| `history_errors.py` | Excepciones de Historial y traducción de errores de SQLite. |
| `repositories/history_repository.py` | Contrato abstracto, separado de la implementación como en los otros módulos. |
| `repositories/sqlite_history_repository.py` | Escritura y consulta parametrizada, paginación, validación de relaciones y reintentos. |
| `repositories/history_connection.py` | Conexiones explícitas y de solo lectura, transacciones y puntos de recuperación. No cambia la conexión general del programa. |
| `services/history_service.py` | `HistoryWriter` y `HistoryQueryService`. Coordina validación y persistencia sin depender de la interfaz. |
| `services/history_actor_service.py` | Identidad técnica de la cuenta Windows. |
| `migrations/history_v1.py` | La misma migración V1, con la misma huella y SQL; importar el archivo no ejecuta la actualización. |

## Correspondencia con la estructura anterior

| Antes | Ahora |
| --- | --- |
| `history/models.py` | `history_models.py` |
| `history/errors.py` | `history_errors.py` |
| `history/actors.py` | `services/history_actor_service.py` |
| `history/connections.py` | `repositories/history_connection.py` |
| `history/repository.py` | Contrato en `repositories/history_repository.py` e implementación en `repositories/sqlite_history_repository.py` |
| `history/service.py` | `services/history_service.py` |
| `history/migrations.py` | `migrations/history_v1.py` |
| `history/__init__.py` | Se retira la fachada; las importaciones señalan expresamente la capa correspondiente. |

Los 28 archivos operativos previos se conservan sin cambios. Los comentarios `fix` identifican la reubicación y sus ajustes de importación. No se altera la migración, no se ejecuta una actualización de la base real y no se vuelven a crear tablas.

## Importaciones para las siguientes etapas

```python
from history_models import HistoryEvent, HistoryFilter, OperationContext
from services.history_actor_service import WindowsActorProvider
from services.history_service import HistoryWriter, HistoryQueryService
from repositories.history_repository import HistoryRepository
from repositories.sqlite_history_repository import SQLiteHistoryRepository
```

El módulo operativo será dueño de la transacción. El escritor debe recibir su misma conexión, con claves foráneas habilitadas antes del inicio de esa transacción. No debe confirmar el negocio si falla el historial. La consulta de Historial abre únicamente conexiones de lectura.

Se conserva el control de reintentos: consultar la operación mediante su identificador antes de repetir una mutación. Las versiones de los datos, los mensajes, las cantidades y la política de conservación no cambian con esta reorganización.

## Pruebas reproducibles

Desde la raíz del proyecto, con el entorno virtual activo:

```powershell
python -B -m unittest discover -s tests -v
```

Las pruebas crean bases temporales a partir del esquema actual de `database.py` y usan únicamente datos sintéticos. La ruta de base se sustituye temporalmente dentro de las pruebas; no se abre ni modifica el inventario empresarial. No se necesita una copia privada de datos para ejecutar la batería en otro equipo.

La prueba de volumen se ejecuta separadamente:

```powershell
python -B -m tests.benchmark_history
```

Prepara 1.000, 10.000 y 100.000 eventos sintéticos. Usa archivos temporales y no genera resultados en el proyecto por defecto. El argumento opcional `--output` permite guardar el informe JSON en una ubicación elegida expresamente.

## Próximo alcance

Integrar primero las operaciones de Activos y después Asignaciones y Préstamos. El controlador y la vista de Historial se incorporarán en su etapa, cuando exista información operativa que consultar. No se crean archivos vacíos de controlador o vista en esta reorganización.

La captura inicial y el empaquetado final de la aplicación siguen siendo tareas de sus respectivas etapas. La configuración de empaquetado existente permanece intacta.
