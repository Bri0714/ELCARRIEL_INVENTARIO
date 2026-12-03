# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""Conexiones explícitas: sin ruta predeterminada ni migración al importar."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3

from history_errors import HistoryValidationError, storage_error


def require_transaction(db):
    # fix: una conexión cerrada/interrumpida también debe dar un error público controlado.
    try:
        if not db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise HistoryValidationError("Historial requiere una transacción activa con relaciones habilitadas.")
    except sqlite3.Error as error:
        raise storage_error(error) from error


@contextmanager
def connection(path: Path | str, *, readonly=False, timeout=0.25):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 <= timeout <= 5:
        raise HistoryValidationError("El tiempo de espera debe estar entre 0 y 5 segundos.")
    db = None
    try:
        uri = Path(path).resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rw")
        db = sqlite3.connect(uri, uri=True, timeout=timeout)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA recursive_triggers=ON")
        if readonly:
            db.execute("PRAGMA query_only=ON")
        yield db
    except sqlite3.Error as error:
        raise storage_error(error) from error
    finally:
        if db is not None:
            db.close()


@contextmanager
def transaction(path, *, timeout=0.25):
    """Propietario explícito para migraciones y pruebas; el escritor no hace commit."""
    with connection(path, timeout=timeout) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise


@contextmanager
def atomic_append(db):
    """Savepoint local: no deja media operación si el llamador maneja el error."""
    require_transaction(db)
    db.execute("SAVEPOINT history_append")
    try:
        yield
        db.execute("RELEASE SAVEPOINT history_append")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO SAVEPOINT history_append")
            db.execute("RELEASE SAVEPOINT history_append")
        raise
