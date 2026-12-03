# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""Contratos independientes de Flet y de los modelos mutables de negocio."""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import hashlib
import json
from typing import Mapping
from uuid import UUID, uuid4

from history_errors import HistoryValidationError


MAX_INT = 2**63 - 1
MAX_PAYLOAD_BYTES = 2 * 1024 * 1024
MODULES = {"asset": "inventario", "assignment": "asignaciones", "loan": "prestamos"}
EVENT_KINDS = {
    "asset.created": "asset", "asset.edited": "asset",
    "asset.retired_partial": "asset", "asset.retired_total": "asset",
    "asset.updated_by_assignment": "asset", "asset.updated_by_loan": "asset",
    "assignment.created": "assignment", "assignment.returned": "assignment",
    "assignment.cancelled": "assignment", "assignment.closed_by_retirement": "assignment",
    "loan.created": "loan", "loan.edited": "loan", "loan.overdue": "loan",
    "loan.returned": "loan", "entity.initial_snapshot": None,
}
OPERATION_EVENTS = {
    "asset.create": {"asset.created"}, "asset.edit": {"asset.edited"},
    "asset.retire": {"asset.retired_partial", "asset.retired_total", "assignment.closed_by_retirement"},
    "assignment.create": {"assignment.created", "asset.updated_by_assignment"},
    "assignment.return": {"assignment.returned", "asset.updated_by_assignment"},
    "assignment.cancel": {"assignment.cancelled", "asset.updated_by_assignment"},
    "loan.create": {"loan.created", "asset.updated_by_loan"},
    "loan.edit": {"loan.edited", "asset.updated_by_loan"},
    "loan.overdue": {"loan.overdue"},
    "loan.return": {"loan.returned", "asset.updated_by_loan"},
    "initial_snapshot": {"entity.initial_snapshot"},
}
SNAPSHOT_FIELDS = {
    "asset": frozenset("id codigo categoria descripcion marca modelo serial cantidad unidad estado disponibilidad ubicacion responsable observaciones fecha_registro causa_baja detalle_baja fecha_baja motivo_edicion disponibilidad_previa".split()),
    "assignment": frozenset("id codigo asset_id responsable cantidad ubicacion observaciones fecha_asignacion estado fecha_cierre".split()),
    "loan": frozenset("id codigo asset_id responsable persona_entrega cantidad estado_equipo_salida fecha_prestamo fecha_vencimiento estado fecha_devolucion estado_equipo_retorno observaciones motivo_edicion".split()),
}


def integer(value, label, minimum=1, maximum=MAX_INT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise HistoryValidationError(f"{label} debe ser un entero entre {minimum} y {maximum}.")
    return value


def text(value, label, maximum=512, optional=False):
    if optional and value is None:
        return value
    if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > maximum:
        raise HistoryValidationError(f"{label} no contiene un texto válido.")
    return value


def uuid_text(value, label):
    try:
        valid = isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, AttributeError):
        valid = False
    if not valid:
        raise HistoryValidationError(f"{label} no es un identificador válido.")
    return value


def utc_text(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise HistoryValidationError("La fecha de registro debe incluir su zona horaria.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def date_text(value):
    if value is None:
        return None
    try:
        valid = isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise HistoryValidationError("La fecha efectiva debe tener formato AAAA-MM-DD y ser válida.")
    return value


def canonical_json(value):
    try:
        result = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if len(result.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise HistoryValidationError("Los datos del evento superan el tamaño permitido; no se han truncado.")
        return result
    except (TypeError, ValueError, RecursionError, UnicodeError) as error:
        if isinstance(error, HistoryValidationError):
            raise
        raise HistoryValidationError("Los datos del evento no se pueden representar de forma segura.") from error


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Actor:
    kind: str
    identifier: str
    label: str
    source: str

    @classmethod
    def system(cls):
        return cls("system", "elcarriel:system", "Sistema", "application")

    def validate(self):
        if self.kind not in ("windows", "system"):
            raise HistoryValidationError("El tipo de operador no es válido.")
        for name in ("identifier", "label", "source"):
            text(getattr(self, name), "Identidad del operador")
        if self.kind == "system" and self != Actor.system():
            raise HistoryValidationError("La identidad automática no es válida.")


@dataclass(frozen=True)
class OperationContext:
    actor: Actor
    operation_type: str
    request_digest: str
    origin: str = "manual"
    operation_id: str = field(default_factory=lambda: str(uuid4()))
    correlation_id: str | None = None
    recorded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @classmethod
    def create(cls, actor, operation_type, request, **kwargs):
        return cls(actor, operation_type, digest(request), **kwargs)

    def record(self):
        if not isinstance(self.actor, Actor):
            raise HistoryValidationError("Indica un operador válido.")
        self.actor.validate()
        # fix: rechazar tipos no textuales sin filtrar excepciones internas al cliente.
        if not isinstance(self.operation_type, str) or self.operation_type not in OPERATION_EVENTS:
            raise HistoryValidationError("El tipo de operación no está permitido.")
        if self.origin not in ("manual", "automatic", "initial_snapshot"):
            raise HistoryValidationError("El origen no está permitido.")
        if (self.origin == "manual") != (self.actor.kind == "windows"):
            raise HistoryValidationError("El operador no corresponde al origen de la operación.")
        if (self.origin == "initial_snapshot") != (self.operation_type == "initial_snapshot"):
            raise HistoryValidationError("La captura inicial debe identificarse como tal.")
        if self.operation_type == "loan.overdue" and self.origin != "automatic":
            raise HistoryValidationError("El vencimiento corresponde al sistema.")
        if not isinstance(self.request_digest, str) or len(self.request_digest) != 64 or any(c not in "0123456789abcdef" for c in self.request_digest):
            raise HistoryValidationError("La identificación del contenido de la solicitud no es válida.")
        return {
            "operation_id": uuid_text(self.operation_id, "Operación"),
            "correlation_id": uuid_text(self.operation_id if self.correlation_id is None else self.correlation_id, "Correlación"),
            "operation_type": self.operation_type, "recorded_at_utc": utc_text(self.recorded_at),
            "actor_kind": self.actor.kind, "actor_id": self.actor.identifier,
            "actor_label": self.actor.label, "actor_source": self.actor.source,
            "origin": self.origin, "request_digest": self.request_digest,
        }


@dataclass(frozen=True)
class HistoryEvent:
    event_type: str
    entity_kind: str
    asset_id: int
    entity_code: str
    after: Mapping
    before: Mapping | None = None
    assignment_id: int | None = None
    loan_id: int | None = None
    effective_on: str | None = None
    reason_code: str | None = None
    reason_text: str | None = None
    quantity_delta: int = 0
    payload_version: int = 1

    def record(self):
        if (not isinstance(self.entity_kind, str) or self.entity_kind not in MODULES
                or not isinstance(self.event_type, str) or self.event_type not in EVENT_KINDS):
            raise HistoryValidationError("El tipo de evento o entidad no está permitido.")
        expected = EVENT_KINDS[self.event_type]
        if expected is not None and self.entity_kind != expected:
            raise HistoryValidationError("El evento no corresponde a la entidad.")
        integer(self.asset_id, "Activo")
        for name in ("assignment_id", "loan_id"):
            value = getattr(self, name)
            if value is not None:
                integer(value, "Referencia")
        if ((self.entity_kind == "assignment") != (self.assignment_id is not None)
                or (self.entity_kind == "loan") != (self.loan_id is not None)):
            raise HistoryValidationError("Las referencias no corresponden al tipo de entidad.")
        text(self.entity_code, "Código")
        text(self.reason_code, "Causa", optional=True)
        text(self.reason_text, "Motivo", maximum=MAX_PAYLOAD_BYTES, optional=True)
        integer(self.quantity_delta, "Variación de cantidad", -MAX_INT, MAX_INT)
        integer(self.payload_version, "Versión", 1, 1)
        date_text(self.effective_on)
        initial = self.event_type == "entity.initial_snapshot"
        created = self.event_type.endswith(".created")
        if (initial or created) != (self.before is None):
            raise HistoryValidationError("El evento requiere sus versiones anterior y posterior, o solo posterior si es un alta.")
        if initial and (self.effective_on is not None or self.quantity_delta != 0):
            raise HistoryValidationError("El estado inicial no simula fechas ni movimientos pasados.")
        if self.entity_kind != "asset" and self.quantity_delta != 0:
            raise HistoryValidationError("Una asignación o préstamo no reduce la cantidad total del activo.")
        before = self._snapshot(self.before) if self.before is not None else None
        after = self._snapshot(self.after)
        if self.entity_kind != "asset" and after["asset_id"] != self.asset_id:
            raise HistoryValidationError("La versión final pertenece a otro activo.")
        if before is not None and before == after:
            raise HistoryValidationError("El evento no contiene ningún cambio.")
        if self.entity_kind == "asset" and not initial:
            difference = after["cantidad"] - (before["cantidad"] if before else 0)
            if difference != self.quantity_delta:
                raise HistoryValidationError("La variación no coincide con las cantidades del activo.")
        return {
            "module": MODULES[self.entity_kind], "event_type": self.event_type,
            "entity_kind": self.entity_kind, "asset_id": self.asset_id,
            "assignment_id": self.assignment_id, "loan_id": self.loan_id,
            "entity_code_snapshot": self.entity_code, "effective_on": self.effective_on,
            "reason_code": self.reason_code, "reason_text": self.reason_text,
            "quantity_delta": self.quantity_delta, "before_json": canonical_json(before) if before is not None else None,
            "after_json": canonical_json(after), "payload_version": self.payload_version,
        }

    def _snapshot(self, snapshot):
        if not isinstance(snapshot, Mapping):
            raise HistoryValidationError("La versión de la entidad debe ser un conjunto de campos.")
        data = dict(snapshot)
        required = {"id", "codigo", "cantidad"}
        if self.entity_kind != "asset":
            required |= {"asset_id", "estado"}
        if not required <= data.keys() or not data.keys() <= SNAPSHOT_FIELDS[self.entity_kind]:
            raise HistoryValidationError("La versión contiene campos desconocidos o le faltan identificadores.")
        entity_id = self.assignment_id or self.loan_id or self.asset_id
        if data["id"] != entity_id or data["codigo"] != self.entity_code:
            raise HistoryValidationError("La versión no corresponde al registro indicado.")
        integer(data["id"], "Identificador de la versión")
        integer(data["cantidad"], "Cantidad", 0)
        if "asset_id" in data:
            integer(data["asset_id"], "Activo de la versión")
        for key, value in data.items():
            if key not in ("id", "asset_id", "cantidad") and value is not None and (not isinstance(value, str) or "\x00" in value):
                raise HistoryValidationError("La versión contiene un campo con tipo no permitido.")
        return data


@dataclass(frozen=True)
class HistoryFilter:
    asset_id: int | None = None
    assignment_id: int | None = None
    loan_id: int | None = None
    operation_id: str | None = None
    module: str | None = None
    event_type: str | None = None
    code: str | None = None
    actor_id: str | None = None
    from_utc: datetime | None = None
    until_utc: datetime | None = None
    before_event_id: int | None = None
    limit: int = 25

    def validate(self):
        integer(self.limit, "Tamaño de página", 1, 100)
        for key in ("asset_id", "assignment_id", "loan_id", "before_event_id"):
            if getattr(self, key) is not None:
                integer(getattr(self, key), "Identificador del filtro")
        if self.operation_id is not None:
            uuid_text(self.operation_id, "Operación")
        if self.module is not None and self.module not in MODULES.values():
            raise HistoryValidationError("El módulo del filtro no es válido.")
        if self.event_type is not None and (not isinstance(self.event_type, str) or self.event_type not in EVENT_KINDS):
            raise HistoryValidationError("La acción del filtro no es válida.")
        for key in ("code", "actor_id"):
            if getattr(self, key) is not None:
                text(getattr(self, key), "Texto del filtro")
        start = utc_text(self.from_utc) if self.from_utc is not None else None
        end = utc_text(self.until_utc) if self.until_utc is not None else None
        if start is not None and end is not None and start >= end:
            raise HistoryValidationError("El inicio del intervalo debe ser anterior al final.")


@dataclass(frozen=True)
class AppendResult:
    operation_id: str
    event_ids: tuple[int, ...]
    replayed: bool = False


@dataclass(frozen=True)
class HistoryPage:
    items: tuple[dict, ...]
    next_before_id: int | None
