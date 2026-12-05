from dataclasses import replace
from datetime import date

from database import get_connection
from models import Assignment, DisponibilidadActivo, EstadoAsignacion
from repositories.assignment_repository import AssignmentRepository
from services.operation_history_service import OperationHistoryService


class SqliteAssignmentRepository(AssignmentRepository):
    """La reserva y el cierre se validan dentro de la transacción de escritura."""

    # fix: la operación y sus efectos en Inventario comparten auditoría y transacción.
    def __init__(self, history=None):
        self.history = history if history is not None else OperationHistoryService()

    @staticmethod
    def _modelo(fila):
        if fila is None:
            return None
        return Assignment(**(dict(fila) | {"estado": EstadoAsignacion(fila["estado"])}))

    def crear(self, asignacion, *, operation_id=None):
        if asignacion.id is not None or asignacion.codigo or asignacion.estado != EstadoAsignacion.ACTIVA or asignacion.fecha_cierre:
            raise ValueError("Solo se pueden registrar asignaciones activas nuevas.")
        with self.history.operation('assignment.create', asignacion.to_dict(), operation_id) as (db, context, replay):
            if replay is not None:
                return self._modelo(self.history.replay(db, context, 'assignment'))
            activo = db.execute("SELECT codigo, cantidad, disponibilidad FROM assets WHERE id=?",
                                (asignacion.asset_id,)).fetchone()
            if activo is None:
                raise ValueError("El activo seleccionado ya no existe.")
            if activo["disponibilidad"] not in (DisponibilidadActivo.DISPONIBLE,
                                                DisponibilidadActivo.EN_BODEGA,
                                                DisponibilidadActivo.ASIGNADO):
                raise ValueError(f"El activo {activo['codigo']} figura como {activo['disponibilidad']}.")
            activas = db.execute("""
                SELECT cantidad, responsable, ubicacion, fecha_asignacion FROM assignments
                WHERE asset_id=? AND estado='Activa' ORDER BY id
            """, (asignacion.asset_id,)).fetchall()
            disponibles = activo["cantidad"] - sum(f["cantidad"] for f in activas)
            if disponibles < asignacion.cantidad:
                detalle = "; ".join(f"{f['responsable']} ({f['ubicacion'] or 'sin área'}, "
                                    f"{f['cantidad']} desde {f['fecha_asignacion']})" for f in activas)
                mensaje = f"{activo['codigo']}: disponibles {disponibles} de {activo['cantidad']}."
                if detalle:
                    mensaje += f" Actualmente asignado a: {detalle}."
                raise ValueError(mensaje)
            asset_before = self.history.assets.asset_snapshot(db, asignacion.asset_id)
            siguiente = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM assignments").fetchone()[0]
            nueva = replace(asignacion, id=siguiente, codigo=Assignment.construir_codigo(siguiente))
            db.execute("""
                INSERT INTO assignments (id,codigo,asset_id,cantidad,responsable,ubicacion,
                                         observaciones,fecha_asignacion,estado)
                VALUES (:id,:codigo,:asset_id,:cantidad,:responsable,:ubicacion,
                        :observaciones,:fecha_asignacion,:estado)
            """, nueva.to_dict())
            self.history.record(db, context, 'assignment.created', 'assignment', None,
                self.history.snapshot(db, 'assignment', nueva.id), assets_before=[asset_before],
                effective_on=nueva.fecha_asignacion)
        return nueva

    def listar(self):
        with get_connection() as db:
            return [self._modelo(f) for f in db.execute("SELECT * FROM assignments ORDER BY id DESC")]

    def obtener_por_id(self, assignment_id):
        with get_connection() as db:
            return self._modelo(db.execute("SELECT * FROM assignments WHERE id=?", (assignment_id,)).fetchone())

    def obtener_por_codigo(self, codigo):
        with get_connection() as db:
            return self._modelo(db.execute("SELECT * FROM assignments WHERE codigo=?",
                                           (codigo.strip().upper(),)).fetchone())

    def cantidad_asignada_activa(self, asset_id):
        with get_connection() as db:
            return db.execute("""SELECT COALESCE(SUM(cantidad),0) FROM assignments
                                 WHERE asset_id=? AND estado='Activa'""", (asset_id,)).fetchone()[0]

    def actualizar(self, asignacion, *, operation_id=None):
        if asignacion.estado not in (EstadoAsignacion.DEVUELTA, EstadoAsignacion.CANCELADA):
            raise ValueError("Selecciona una operación de cierre válida.")
        operation_type = 'assignment.return' if asignacion.estado == EstadoAsignacion.DEVUELTA else 'assignment.cancel'
        request = {'assignment_id': asignacion.id, 'estado': asignacion.estado}
        with self.history.operation(operation_type, request, operation_id) as (db, context, replay):
            if replay is not None:
                return self._modelo(self.history.replay(db, context, 'assignment'))
            before = self.history.snapshot(db, 'assignment', asignacion.id)
            asset_before = self.history.assets.asset_snapshot(db, before['asset_id'])
            cambio = db.execute("""UPDATE assignments SET estado=?, fecha_cierre=?
                                   WHERE id=? AND estado='Activa'""",
                                (asignacion.estado, date.today().isoformat(), asignacion.id))
            if cambio.rowcount != 1:
                raise ValueError("Esta asignación ya se cerró o no existe.")
            resultado = self._modelo(db.execute("SELECT * FROM assignments WHERE id=?",
                                                (asignacion.id,)).fetchone())
            after = self.history.snapshot(db, 'assignment', asignacion.id)
            self.history.record(db, context,
                'assignment.returned' if asignacion.estado == EstadoAsignacion.DEVUELTA else 'assignment.cancelled',
                'assignment', before, after, assets_before=[asset_before], effective_on=after['fecha_cierre'])
        return resultado
