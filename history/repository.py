"""Repositorio con consultas parametrizadas y paginación por cursor."""

from abc import ABC, abstractmethod
import json
import sqlite3

from .connections import atomic_append, require_transaction
from .errors import HistoryConflictError, HistoryValidationError, storage_error
from .models import AppendResult, HistoryFilter, HistoryPage, integer, utc_text


OPERATION_COLUMNS = ("operation_id", "correlation_id", "operation_type", "recorded_at_utc", "actor_kind",
                     "actor_id", "actor_label", "actor_source", "origin", "request_digest", "payload_digest", "event_count")
EVENT_COLUMNS = ("operation_id", "sequence", "recorded_at_utc", "actor_id", "module", "event_type", "entity_kind", "asset_id", "assignment_id", "loan_id",
                 "entity_code_snapshot", "effective_on", "reason_code", "reason_text", "quantity_delta", "before_json", "after_json", "payload_version")
OPERATION_INSERT = "INSERT INTO history_operations (" + ",".join(OPERATION_COLUMNS) + ") VALUES (" + ",".join("?" for _ in OPERATION_COLUMNS) + ")"
EVENT_INSERT = "INSERT INTO history_events (" + ",".join(EVENT_COLUMNS) + ") VALUES (" + ",".join("?" for _ in EVENT_COLUMNS) + ")"
SUMMARY_COLUMNS = """e.event_id,e.operation_id,e.sequence,e.module,e.event_type,e.entity_kind,e.asset_id,
    e.assignment_id,e.loan_id,e.entity_code_snapshot,e.effective_on,e.quantity_delta,
    o.recorded_at_utc,o.actor_kind,o.actor_id,o.actor_label,o.origin,o.operation_type,o.correlation_id"""


def rows(db, sql, parameters=()):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in cursor.execute(sql, parameters)]
    finally:
        cursor.close()


class HistoryRepository(ABC):
    @abstractmethod
    def append(self, db, operation, events, payload_digest) -> AppendResult:
        raise NotImplementedError

    @abstractmethod
    def find_operation(self, db, operation) -> AppendResult | None:
        raise NotImplementedError

    @abstractmethod
    def list_events(self, db, filters: HistoryFilter) -> HistoryPage:
        raise NotImplementedError

    @abstractmethod
    def get_event(self, db, event_id: int) -> dict | None:
        raise NotImplementedError


class SQLiteHistoryRepository(HistoryRepository):
    def find_operation(self, db, operation):
        try:
            found = rows(db, "SELECT * FROM history_operations WHERE operation_id=?", (operation["operation_id"],))
            if not found:
                return None
            stored = found[0]
            # La fecha de ejecución puede variar al reintentar; identidad, comando y contenido no.
            if any(stored[key] != value for key, value in operation.items() if key != "recorded_at_utc"):
                raise HistoryConflictError("La solicitud ya existe con otros datos. Actualiza antes de continuar.")
            ids = tuple(row[0] for row in db.execute("SELECT event_id FROM history_events WHERE operation_id=? ORDER BY sequence", (operation["operation_id"],)))
            if len(ids) != stored["event_count"]:
                raise HistoryConflictError("La operación de historial está incompleta. Se requiere revisión antes de continuar.")
            return AppendResult(operation["operation_id"], ids, True)
        except sqlite3.Error as error:
            raise storage_error(error) from error

    def append(self, db, operation, events, payload_digest):
        try:
            require_transaction(db)
            old = self.find_operation(db, operation)
            if old is not None:
                saved_digest = db.execute("SELECT payload_digest FROM history_operations WHERE operation_id=?", (operation["operation_id"],)).fetchone()[0]
                if saved_digest != payload_digest:
                    raise HistoryConflictError("La solicitud ya se guardó con eventos diferentes.")
                return old
            ids = []
            with atomic_append(db):
                header = {**operation, "payload_digest": payload_digest, "event_count": len(events)}
                db.execute(OPERATION_INSERT, tuple(header[key] for key in OPERATION_COLUMNS))
                for sequence, event in enumerate(events, 1):
                    # No compara el antes con el registro actual: pertenece al inicio de la operación.
                    table = {"asset": "assets", "assignment": "assignments", "loan": "loans"}[event["entity_kind"]]
                    entity_id = event["assignment_id"] or event["loan_id"] or event["asset_id"]
                    current = rows(db, f"SELECT * FROM {table} WHERE id=?", (entity_id,))
                    after = json.loads(event["after_json"])
                    if not current or any(key not in current[0] or current[0][key] != value for key, value in after.items()):
                        raise HistoryValidationError("La versión final no coincide con el registro guardado en la operación.")
                    record = {**event, "operation_id": operation["operation_id"], "sequence": sequence,
                              "recorded_at_utc": operation["recorded_at_utc"], "actor_id": operation["actor_id"]}
                    ids.append(db.execute(EVENT_INSERT, tuple(record[key] for key in EVENT_COLUMNS)).lastrowid)
            return AppendResult(operation["operation_id"], tuple(ids))
        except sqlite3.Error as error:
            raise storage_error(error) from error

    def list_events(self, db, filters=HistoryFilter()):
        if not isinstance(filters, HistoryFilter):
            raise HistoryValidationError("Indica filtros de historial válidos.")
        filters.validate()
        where, parameters = [], []
        for attribute, column in (("asset_id", "e.asset_id"), ("assignment_id", "e.assignment_id"),
                                  ("loan_id", "e.loan_id"), ("operation_id", "e.operation_id"),
                                  ("module", "e.module"), ("event_type", "e.event_type"),
                                  ("code", "e.entity_code_snapshot"), ("actor_id", "e.actor_id")):
            value = getattr(filters, attribute)
            if value is not None:
                where.append(column + "=?")
                parameters.append(value)
        if filters.before_event_id is not None:
            where.append("e.event_id<?")
            parameters.append(filters.before_event_id)
        for value, comparison in ((filters.from_utc, ">="), (filters.until_utc, "<")):
            if value is not None:
                where.append("e.recorded_at_utc" + comparison + "?")
                parameters.append(utc_text(value))
        # fix: primero limitar IDs mediante índices; unir y leer detalles solo de esa página.
        selected = "SELECT e.event_id FROM history_events e"
        if where:
            selected += " WHERE " + " AND ".join(where)
        selected += " ORDER BY e.event_id DESC LIMIT ?"
        sql = ("WITH selected AS MATERIALIZED (" + selected + ") SELECT " + SUMMARY_COLUMNS
               + " FROM selected s JOIN history_events e ON e.event_id=s.event_id"
               + " JOIN history_operations o ON o.operation_id=e.operation_id ORDER BY e.event_id DESC")
        parameters.append(filters.limit + 1)
        try:
            found = rows(db, sql, parameters)
            more = len(found) > filters.limit
            found = found[:filters.limit]
            return HistoryPage(tuple(found), found[-1]["event_id"] if more else None)
        except sqlite3.Error as error:
            raise storage_error(error) from error

    def get_event(self, db, event_id):
        integer(event_id, "Evento")
        try:
            found = rows(db, "SELECT " + SUMMARY_COLUMNS + ",e.reason_code,e.reason_text,e.before_json,e.after_json,e.payload_version FROM history_events e JOIN history_operations o ON o.operation_id=e.operation_id WHERE e.event_id=?", (event_id,))
            if not found:
                return None
            result = found[0]
            result["before"] = json.loads(result.pop("before_json") or "null")
            result["after"] = json.loads(result.pop("after_json"))
            return result
        except sqlite3.Error as error:
            raise storage_error(error) from error
