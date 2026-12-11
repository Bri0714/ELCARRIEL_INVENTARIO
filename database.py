"""
Configuración de la base de datos SQLite.
"""

import sqlite3
import os
import sys

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


# ============================================================
# CONFIGURACIÓN
# ============================================================
BASE_DIR = Path(__file__).resolve().parent


def resolve_database_path() -> Path:
    """Separa la base del ejecutable y conserva la ruta del entorno de desarrollo."""
    configured = os.environ.get("ELCARRIEL_DATA_DIR")
    if configured:
        directory = Path(configured)
        if not directory.is_absolute():
            raise ValueError("ELCARRIEL_DATA_DIR debe indicar una carpeta absoluta.")
    elif getattr(sys, "frozen", False):
        directory = Path(os.environ["LOCALAPPDATA"]) / "ElCarriel" / "Inventario"
    else:
        directory = BASE_DIR / "data"
    return directory / "inventario_sistemas.db"


DATABASE_PATH = resolve_database_path()


# ============================================================
# CONEXIÓN
# ============================================================

@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Abre una conexión SQLite.

    Al terminar:
    - hace commit si todo salió correctamente;
    - hace rollback si ocurrió un error;
    - siempre cierra la conexión.
    """

    # Creamos la carpeta "data" si todavía no existe.
    DATABASE_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    connection = sqlite3.connect(
        DATABASE_PATH
    )
    # fix: evitar publicar la ruta del inventario en la consola.

    # Nos permite consultar columnas por nombre:
    # row["codigo"], row["descripcion"], etc.
    connection.row_factory = sqlite3.Row

    try:
        yield connection
        # Confirmamos los cambios.
        connection.commit()

    except Exception:
        # Si algo falla, deshacemos la operación.
        connection.rollback()

        # Volvemos a lanzar el error para que
        # pueda ser manejado por otra capa.
        raise

    finally:
        # La conexión siempre debe cerrarse.
        connection.close()


# ============================================================
# INICIALIZACIÓN
# ============================================================

def initialize_database() -> None:
    """
    Crea las tablas necesarias si todavía no existen.
    """

    with get_connection() as connection:

        connection.execute("BEGIN")  # fix: crear tabla e índice en una sola transacción.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assets (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                codigo TEXT NOT NULL UNIQUE,

                categoria TEXT NOT NULL,

                descripcion TEXT NOT NULL,

                marca TEXT NOT NULL DEFAULT '',

                modelo TEXT NOT NULL DEFAULT '',

                serial TEXT NOT NULL DEFAULT '',

                cantidad INTEGER NOT NULL
                    CHECK (cantidad >= 0),

                unidad TEXT NOT NULL,

                estado TEXT NOT NULL,

                disponibilidad TEXT NOT NULL,

                ubicacion TEXT NOT NULL DEFAULT '',

                responsable TEXT NOT NULL DEFAULT '',

                observaciones TEXT NOT NULL DEFAULT '',

                fecha_registro TEXT NOT NULL
            )
            """
        )

        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_assets_categoria
            ON assets(categoria)
            """
        )
        # fix: ampliar el estado de cierre conservando las asignaciones existentes.
        esquema = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='assignments'").fetchone()
        migrar = esquema is not None and "'Cerrada por baja'" not in esquema["sql"]
        if migrar:
            connection.execute("ALTER TABLE assignments RENAME TO assignments_anterior")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL UNIQUE,
                asset_id INTEGER NOT NULL REFERENCES assets(id),
                responsable TEXT NOT NULL CHECK(trim(responsable) <> ''),
                ubicacion TEXT NOT NULL DEFAULT '',
                cantidad INTEGER NOT NULL CHECK(typeof(cantidad)='integer' AND cantidad > 0),
                observaciones TEXT NOT NULL DEFAULT '',
                fecha_asignacion TEXT NOT NULL,
                estado TEXT NOT NULL CHECK(estado IN ('Activa','Devuelta','Cancelada','Cerrada por baja')),
                fecha_cierre TEXT,
                CHECK((estado='Activa') = (fecha_cierre IS NULL))
            )
        """)
        # fix: tabla independiente para préstamos, con devolución y condición inicial/final.
        connection.execute("""
            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL UNIQUE,
                asset_id INTEGER NOT NULL REFERENCES assets(id),
                responsable TEXT NOT NULL CHECK(trim(responsable) <> ''),
                persona_entrega TEXT NOT NULL CHECK(trim(persona_entrega) <> ''),
                cantidad INTEGER NOT NULL CHECK(typeof(cantidad)='integer' AND cantidad > 0),
                estado_equipo_salida TEXT NOT NULL,
                fecha_prestamo TEXT NOT NULL,
                fecha_vencimiento TEXT NOT NULL,
                estado TEXT NOT NULL CHECK(estado IN ('Activo','Vencido','Entregado')),
                fecha_devolucion TEXT,
                estado_equipo_retorno TEXT,
                observaciones TEXT NOT NULL DEFAULT '',
                motivo_edicion TEXT NOT NULL DEFAULT '',
                CHECK((estado='Entregado') = (fecha_devolucion IS NOT NULL))
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS idx_loans_asset_state ON loans(asset_id, estado)")
        if migrar:
            campos = "id,codigo,asset_id,responsable,ubicacion,cantidad,observaciones,fecha_asignacion,estado,fecha_cierre"
            connection.execute(f"INSERT INTO assignments ({campos}) SELECT {campos} FROM assignments_anterior")
            connection.execute("DROP TABLE assignments_anterior")
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_assignments_asset_estado
            ON assignments(asset_id, estado)
        """)
        # fix: recordar la ubicación de stock anterior para restaurarla al liberar unidades.
        columnas = {fila["name"] for fila in connection.execute("PRAGMA table_info(assets)")}
        for campo in ("causa_baja", "detalle_baja", "fecha_baja", "motivo_edicion"):
            if campo not in columnas:
                connection.execute(f"ALTER TABLE assets ADD COLUMN {campo} TEXT NOT NULL DEFAULT ''")
        if "disponibilidad_previa" not in columnas:
            connection.execute("ALTER TABLE assets ADD COLUMN disponibilidad_previa TEXT")

        # fix: actualizar Inventario dentro de la misma transacción que la asignación.
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS asignacion_completa
            AFTER INSERT ON assignments WHEN NEW.estado = 'Activa'
            BEGIN
                UPDATE assets SET disponibilidad_previa =
                    CASE WHEN disponibilidad = 'Asignado' THEN 'Disponible' ELSE disponibilidad END,
                    disponibilidad = 'Asignado'
                WHERE id = NEW.asset_id AND disponibilidad_previa IS NULL
                  AND disponibilidad IN ('Disponible', 'En bodega', 'Asignado')
                  AND cantidad = (SELECT SUM(cantidad) FROM assignments
                                  WHERE asset_id = NEW.asset_id AND estado = 'Activa');
            END
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS asignacion_cerrada
            AFTER UPDATE OF estado ON assignments
            WHEN OLD.estado = 'Activa' AND NEW.estado IN ('Devuelta', 'Cancelada')
            BEGIN
                UPDATE assets SET disponibilidad = disponibilidad_previa, disponibilidad_previa = NULL
                WHERE id = NEW.asset_id AND disponibilidad = 'Asignado'
                  AND disponibilidad_previa IS NOT NULL;
            END
        """)
