from dataclasses import replace
from datetime import date

from database import get_connection
from models import EstadoActivo


class AssetActions:
    causas = ("Daño irreparable", "Pérdida confirmada", "Obsolescencia", "Otra")

    @staticmethod
    def _leer(db, activo_id):
        fila = db.execute("SELECT * FROM assets WHERE id=?", (activo_id,)).fetchone()
        if fila is None:
            raise ValueError("El activo ya no existe.")
        asignaciones = db.execute("""
            SELECT codigo, responsable, ubicacion, cantidad FROM assignments
            WHERE asset_id=? AND estado='Activa' ORDER BY id
        """, (activo_id,)).fetchall()
        return dict(fila), [dict(a) for a in asignaciones]

    def consultar(self, activo_id):
        with get_connection() as db:
            db.execute("BEGIN")
            return self._leer(db, activo_id)

    def _validar(self, db, activo, original):
        db.execute("BEGIN IMMEDIATE")
        if self._leer(db, activo.id) != original:
            raise ValueError("El activo o su asignación cambió. Cierra y actualiza el inventario.")
        if original[0]["disponibilidad"] == "Dado de baja":
            raise ValueError("El activo ya fue dado de baja.")

    def editar(self, activo, original, descripcion, marca, modelo, serial, estado, observaciones, motivo):
        if not motivo.strip():
            raise ValueError("Indica el motivo de la edición.")
        nuevo = replace(activo, descripcion=descripcion, marca=marca, modelo=modelo,
                        serial=serial, estado=EstadoActivo(estado), observaciones=observaciones)
        with get_connection() as db:
            self._validar(db, activo, original)
            db.execute("""UPDATE assets SET descripcion=?, marca=?, modelo=?, serial=?, estado=?,
                          observaciones=?, motivo_edicion=? WHERE id=?""",
                       (nuevo.descripcion, nuevo.marca, nuevo.modelo, nuevo.serial, nuevo.estado,
                        nuevo.observaciones, motivo.strip(), activo.id))

    def retirar(self, activo, original, causa, detalle, cantidad):
        if causa not in self.causas or not detalle.strip():
            raise ValueError("Selecciona una causa y explica el motivo de la baja.")
        if not cantidad.strip().isdecimal() or len(cantidad.strip()) > 19:
            raise ValueError("La cantidad debe ser un entero positivo.")
        unidades = int(cantidad)
        fecha = date.today().isoformat()
        with get_connection() as db:
            self._validar(db, activo, original)
            ficha, asignaciones = original
            total = ficha["cantidad"]
            if not 1 <= unidades <= total:
                raise ValueError(f"La cantidad debe estar entre 1 y {total}.")
            completa = unidades == total
            ocupadas = sum(a["cantidad"] for a in asignaciones)
            # fix: consultar préstamos dentro de la transacción de baja; incluir vencidos
            # y reservas creadas después de abrir el formulario, usando el índice existente.
            prestadas = db.execute("""
                SELECT COALESCE(SUM(cantidad), 0) FROM loans
                WHERE asset_id=? AND estado IN ('Activo', 'Vencido')
            """, (activo.id,)).fetchone()[0]
            # fix: una entrega anterior al módulo no acredita unidades libres para retirar.
            if ficha["disponibilidad"] == "En préstamo" and (
                not prestadas or ficha["disponibilidad_previa"] not in ("Disponible", "En bodega")
            ):
                raise ValueError(
                    "Este activo figura En préstamo, pero sus datos no permiten confirmar "
                    "las unidades libres. Revisa el préstamo antes de darlo de baja."
                )
            libres = total - ocupadas - prestadas
            # fix: nunca retirar unidades prestadas ni cerrar préstamos mediante una baja.
            if prestadas and unidades > libres:
                raise ValueError(
                    f"No puedes dar de baja {unidades} unidad(es). "
                    f"Solo hay {max(0, libres)} libre(s): {prestadas} están en préstamos "
                    f"activos o vencidos y {ocupadas} en asignaciones activas. "
                    "Revisa las cantidades o gestiona los préstamos en el módulo Préstamos."
                )
            if not completa and unidades > total - ocupadas:
                raise ValueError("La baja parcial supera las unidades libres. Revisa las asignaciones activas.")
            disponibilidad = ficha["disponibilidad"]
            previa = ficha["disponibilidad_previa"]
            if completa:
                db.execute("""UPDATE assignments SET estado='Cerrada por baja', fecha_cierre=?
                              WHERE asset_id=? AND estado='Activa'""", (fecha, activo.id))
                disponibilidad, previa = "Dado de baja", None
            elif ocupadas == total - unidades and disponibilidad in ("Disponible", "En bodega"):
                previa, disponibilidad = disponibilidad, "Asignado"
            db.execute("""UPDATE assets SET cantidad=?, disponibilidad=?, disponibilidad_previa=?,
                          causa_baja=?, detalle_baja=?, fecha_baja=? WHERE id=?""",
                       (total-unidades, disponibilidad, previa, causa, detalle.strip(), fecha, activo.id))
