from dataclasses import replace
from datetime import date

from database import get_connection
from models import Assignment, DisponibilidadActivo, EstadoAsignacion
from repositories.assignment_repository import AssignmentRepository


class SqliteAssignmentRepository(AssignmentRepository):
    """La reserva y el cierre se validan dentro de la transacción de escritura."""

    @staticmethod
    def _modelo(fila):
        if fila is None:
            return None
        return Assignment(**(dict(fila) | {"estado": EstadoAsignacion(fila["estado"])}))

    def crear(self, asignacion):
        if asignacion.id is not None or asignacion.codigo or asignacion.estado != EstadoAsignacion.ACTIVA or asignacion.fecha_cierre:
            raise ValueError("Solo se pueden registrar asignaciones activas nuevas.")
        with get_connection() as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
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
            siguiente = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM assignments").fetchone()[0]
            nueva = replace(asignacion, id=siguiente, codigo=Assignment.construir_codigo(siguiente))
            db.execute("""
                INSERT INTO assignments (id,codigo,asset_id,cantidad,responsable,ubicacion,
                                         observaciones,fecha_asignacion,estado)
                VALUES (:id,:codigo,:asset_id,:cantidad,:responsable,:ubicacion,
                        :observaciones,:fecha_asignacion,:estado)
            """, nueva.to_dict())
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

    def actualizar(self, asignacion):
        if asignacion.estado not in (EstadoAsignacion.DEVUELTA, EstadoAsignacion.CANCELADA):
            raise ValueError("Selecciona una operación de cierre válida.")
        with get_connection() as db:
            db.execute("BEGIN IMMEDIATE")
            cambio = db.execute("""UPDATE assignments SET estado=?, fecha_cierre=?
                                   WHERE id=? AND estado='Activa'""",
                                (asignacion.estado, date.today().isoformat(), asignacion.id))
            if cambio.rowcount != 1:
                raise ValueError("Esta asignación ya se cerró o no existe.")
            resultado = self._modelo(db.execute("SELECT * FROM assignments WHERE id=?",
                                                (asignacion.id,)).fetchone())
        return resultado
