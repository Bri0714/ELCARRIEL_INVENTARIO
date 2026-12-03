# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""Errores públicos de Historial; mensajes sin datos privados ni SQL."""

import sqlite3


class HistoryError(Exception):
    pass


class HistoryValidationError(HistoryError, ValueError):
    pass


class HistoryConflictError(HistoryError):
    pass


class HistoryStorageError(HistoryError):
    pass


class HistoryBusyError(HistoryStorageError):
    pass


class HistorySchemaError(HistoryStorageError):
    pass


def storage_error(error: sqlite3.Error) -> HistoryStorageError:
    code = getattr(error, "sqlite_errorcode", 0) & 255
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return HistoryBusyError("La base está ocupada. Espera un momento y vuelve a intentar la operación.")
    if isinstance(error, sqlite3.IntegrityError):
        return HistoryStorageError("No se pudo guardar el historial: sus datos o relaciones no son válidos.")
    return HistoryStorageError("No se pudo completar el acceso al historial. La operación no debe confirmarse.")
