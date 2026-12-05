from dataclasses import replace
from datetime import date
import sqlite3

from database import get_connection
from models import EstadoActivo, EstadoPrestamo, Loan
from repositories.loan_repository import LoanRepository
from services.operation_history_service import OperationHistoryService
from services.asset_history_service import asset_history_transaction


class SqliteLoanRepository(LoanRepository):
    # fix: incorporar auditoría sin alterar las reglas de reserva y devolución.
    def __init__(self, history=None):
        self.history = history if history is not None else OperationHistoryService()

    @staticmethod
    def _modelo(row):
        if row is None:
            return None
        data = dict(row)
        data['estado_equipo_salida'] = EstadoActivo(data['estado_equipo_salida'])
        data['estado_equipo_retorno'] = EstadoActivo(data['estado_equipo_retorno']) if data['estado_equipo_retorno'] else None
        data['estado'] = EstadoPrestamo(data['estado'])
        return Loan(**data)

    def _vencer(self, db):
        # fix: leer, cambiar y auditar bajo el mismo bloqueo; una recarga no repite eventos.
        today = date.today().isoformat()
        while True:
            batch = db.execute("""SELECT * FROM loans WHERE estado='Activo' AND fecha_vencimiento < ?
                                  ORDER BY id LIMIT 500""", (today,)).fetchall()
            if not batch:
                break
            previous = [dict(row) for row in batch]
            db.executemany("UPDATE loans SET estado='Vencido' WHERE id=? AND estado='Activo'",
                           [(row['id'],) for row in previous])
            self.history.record_overdue(db, previous)

    def _consultar(self, sql, parameters=()):
        # fix: si no hay vencimientos pendientes, Actualizar conserva una conexión de lectura.
        with get_connection() as db:
            db.execute('BEGIN')
            pending = db.execute("SELECT 1 FROM loans WHERE estado='Activo' AND fecha_vencimiento < ? LIMIT 1",
                                 (date.today().isoformat(),)).fetchone()
            if pending is None:
                return db.execute(sql, parameters).fetchall()
        with asset_history_transaction() as db:
            self._vencer(db)  # Revalidar después de adquirir el bloqueo evita carreras.
            return db.execute(sql, parameters).fetchall()

    def crear(self, prestamo, *, operation_id=None):
        if prestamo.estado != EstadoPrestamo.ACTIVO or prestamo.id is not None:
            raise ValueError('Solo se pueden registrar préstamos nuevos en estado Activo.')
        with self.history.operation('loan.create', prestamo.to_dict(), operation_id) as (db, context, replay):
            if replay is not None:
                return self._modelo(self.history.replay(db, context, 'loan'))
            self._vencer(db)
            asset = db.execute('SELECT * FROM assets WHERE id=?', (prestamo.asset_id,)).fetchone()
            if asset is None:
                raise ValueError('El activo seleccionado ya no existe en Inventario.')
            if asset['disponibilidad'] not in ('Disponible', 'En bodega', 'En préstamo'):
                raise ValueError(f"No se puede prestar {asset['codigo']}: su disponibilidad es {asset['disponibilidad']}. Solo se prestan activos Disponibles o En bodega.")
            if asset['estado'] not in ('Nuevo', 'Operativo', 'Regular'):
                raise ValueError(f"No se puede prestar {asset['codigo']}: su condición es {asset['estado']}. Primero debe revisarse, repararse o darse de alta.")
            active = db.execute("SELECT COALESCE(SUM(cantidad),0) FROM assignments WHERE asset_id=? AND estado='Activa'", (prestamo.asset_id,)).fetchone()[0]
            if active:
                raise ValueError(f"No se puede prestar {asset['codigo']}: tiene {active} unidad(es) comprometida(s) en una asignación activa.")
            en_prestamo = db.execute("SELECT COALESCE(SUM(cantidad),0) FROM loans WHERE asset_id=? AND estado IN ('Activo','Vencido')", (prestamo.asset_id,)).fetchone()[0]
            # fix: un préstamo anterior al módulo no acredita stock libre ni ubicación de retorno.
            if asset['disponibilidad']=='En préstamo' and (not en_prestamo or asset['disponibilidad_previa'] not in ('Disponible','En bodega')):
                raise ValueError('Este activo figura En préstamo sin un préstamo vigente registrado en este módulo. Revisa su entrega anterior antes de volver a prestarlo.')
            libres = asset['cantidad'] - active - en_prestamo
            if prestamo.cantidad > libres:
                raise ValueError(f"No hay suficientes unidades libres de {asset['codigo']}. Disponibles: {libres} de {asset['cantidad']}.")
            if asset['disponibilidad'] != 'En préstamo' and asset['disponibilidad_previa'] is not None:
                raise ValueError('El inventario está reservado por otra operación. Actualiza la pantalla y vuelve a intentar.')
            next_id = db.execute('SELECT COALESCE(MAX(id),0)+1 FROM loans').fetchone()[0]
            codigo = f'PRE-{next_id:06d}'
            db.execute('''INSERT INTO loans (id,codigo,asset_id,responsable,persona_entrega,cantidad,estado_equipo_salida,
                          fecha_prestamo,fecha_vencimiento,estado,observaciones) VALUES (?,?,?,?,?,?,?,?,?,'Activo',?)''',
                       (next_id,codigo,prestamo.asset_id,prestamo.responsable,prestamo.persona_entrega,prestamo.cantidad,
                        prestamo.estado_equipo_salida.value,prestamo.fecha_prestamo,prestamo.fecha_vencimiento,prestamo.observaciones))
            db.execute("UPDATE assets SET disponibilidad_previa=CASE WHEN disponibilidad='En préstamo' THEN disponibilidad_previa ELSE disponibilidad END, disponibilidad='En préstamo' WHERE id=?", (prestamo.asset_id,))
            after = self.history.snapshot(db, 'loan', next_id)
            self.history.record(db, context, 'loan.created', 'loan', None, after,
                                assets_before=[dict(asset)], effective_on=after['fecha_prestamo'])
            result = self._modelo(after)
        return result

    def listar(self):
        return [self._modelo(row) for row in self._consultar('SELECT * FROM loans ORDER BY id DESC')]

    def obtener_por_id(self, loan_id):
        rows = self._consultar('SELECT * FROM loans WHERE id=?', (loan_id,))
        return self._modelo(rows[0] if rows else None)

    def actualizar(self, prestamo, *, operation_id=None):
        if prestamo.id is None or not prestamo.motivo_edicion.strip():
            raise ValueError('Indica el motivo de la edición para conservar la trazabilidad.')
        # fix: los campos derivados del estado no cambian la identidad del reintento.
        request = {key: value for key, value in prestamo.to_dict().items()
                   if key not in ('estado', 'fecha_devolucion', 'estado_equipo_retorno')}
        with self.history.operation('loan.edit', request, operation_id) as (db, context, replay):
            if replay is not None:
                return self._modelo(self.history.replay(db, context, 'loan'))
            self._vencer(db)
            old = db.execute("SELECT * FROM loans WHERE id=? AND estado IN ('Activo','Vencido')",(prestamo.id,)).fetchone()
            if old is None:
                raise ValueError('Solo se pueden editar préstamos que no hayan sido entregados.')
            assets_before = [self.history.assets.asset_snapshot(db, old['asset_id'])]
            if prestamo.asset_id != old['asset_id']:
                assets_before.append(self.history.assets.asset_snapshot(db, prestamo.asset_id))
            if prestamo.asset_id != old['asset_id'] or prestamo.cantidad != old['cantidad']:
                a = db.execute('SELECT * FROM assets WHERE id=?',(prestamo.asset_id,)).fetchone()
                if a is None or a['disponibilidad'] not in ('Disponible','En bodega') or a['estado'] not in ('Nuevo','Operativo','Regular') or a['disponibilidad_previa'] is not None:
                    raise ValueError('El nuevo activo no está disponible para préstamo.')
                asignada=db.execute("SELECT COALESCE(SUM(cantidad),0) FROM assignments WHERE asset_id=? AND estado='Activa'",(prestamo.asset_id,)).fetchone()[0]
                if asignada:
                    raise ValueError('No se puede cambiar a un activo con unidades comprometidas en asignaciones activas.')
                prestada=db.execute("SELECT COALESCE(SUM(cantidad),0) FROM loans WHERE asset_id=? AND estado IN ('Activo','Vencido')",(prestamo.asset_id,)).fetchone()[0]
                if prestamo.cantidad > a['cantidad']-asignada-prestada:
                    raise ValueError(f"Solo quedan {a['cantidad']-asignada-prestada} unidades libres del activo nuevo.")
                if db.execute("SELECT 1 FROM loans WHERE asset_id=? AND estado IN ('Activo','Vencido') AND id<>?",(prestamo.asset_id,prestamo.id)).fetchone():
                    raise ValueError('El nuevo activo ya tiene un préstamo vigente.')
                db.execute("UPDATE assets SET disponibilidad=disponibilidad_previa, disponibilidad_previa=NULL WHERE id=?",(old['asset_id'],))
                db.execute("UPDATE assets SET disponibilidad_previa=disponibilidad, disponibilidad='En préstamo' WHERE id=?",(prestamo.asset_id,))
            estado = 'Vencido' if prestamo.fecha_vencimiento < date.today().isoformat() else 'Activo'
            db.execute('''UPDATE loans SET asset_id=?, responsable=?, persona_entrega=?, cantidad=?, estado_equipo_salida=?,
                          fecha_prestamo=?, fecha_vencimiento=?, estado=?, observaciones=?, motivo_edicion=? WHERE id=?''',
                       (prestamo.asset_id,prestamo.responsable,prestamo.persona_entrega,prestamo.cantidad,
                        prestamo.estado_equipo_salida.value,prestamo.fecha_prestamo,prestamo.fecha_vencimiento,
                        estado,prestamo.observaciones,prestamo.motivo_edicion,prestamo.id))
            after = self.history.snapshot(db, 'loan', prestamo.id)
            self.history.record(db, context, 'loan.edited', 'loan', dict(old), after,
                                assets_before=assets_before, reason_text=prestamo.motivo_edicion)
            result=self._modelo(after)
        return result

    def devolver(self, loan_id, condicion, observaciones, *, operation_id=None):
        EstadoActivo(condicion)
        request = {'loan_id': loan_id, 'condicion': condicion, 'observaciones': observaciones.strip()}
        with self.history.operation('loan.return', request, operation_id) as (db, context, replay):
            if replay is not None:
                return self._modelo(self.history.replay(db, context, 'loan'))
            self._vencer(db)
            row=db.execute("SELECT * FROM loans WHERE id=? AND estado IN ('Activo','Vencido')",(loan_id,)).fetchone()
            if row is None: raise ValueError('Este préstamo ya fue entregado o no existe.')
            asset_before = self.history.assets.asset_snapshot(db, row['asset_id'])
            db.execute("UPDATE loans SET estado='Entregado', fecha_devolucion=?, estado_equipo_retorno=?, observaciones=CASE WHEN ?='' THEN observaciones ELSE observaciones || char(10) || 'Devolución: ' || ? END WHERE id=?",
                       (date.today().isoformat(),condicion,observaciones.strip(),observaciones.strip(),loan_id))
            remaining=db.execute("SELECT COALESCE(SUM(cantidad),0) FROM loans WHERE asset_id=? AND estado IN ('Activo','Vencido')",(row['asset_id'],)).fetchone()[0]
            if remaining:
                db.execute("UPDATE assets SET estado=? WHERE id=?",(condicion,row['asset_id']))
            else:
                db.execute("UPDATE assets SET disponibilidad=disponibilidad_previa, disponibilidad_previa=NULL, estado=? WHERE id=? AND disponibilidad='En préstamo'",(condicion,row['asset_id']))
            after = self.history.snapshot(db, 'loan', loan_id)
            self.history.record(db, context, 'loan.returned', 'loan', dict(row), after,
                assets_before=[asset_before], effective_on=after['fecha_devolucion'],
                reason_text=observaciones.strip() or None)
            return self._modelo(after)
