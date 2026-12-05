from dataclasses import replace
from datetime import date
from models import EstadoActivo, EstadoPrestamo, Loan


class LoanController:
    def __init__(self, repository, assets):
        self.repository, self.assets = repository, assets

    def registrar(self, asset_id, responsable, entrega, cantidad, condicion, inicio, vencimiento, notas, aceptar_regular=False, *, operation_id=None):
        # fix: validar cantidad sin truncar decimales y consultar solo el activo elegido.
        if isinstance(cantidad,bool) or not str(cantidad).isascii() or not str(cantidad).isdecimal() or not 1 <= int(cantidad) <= 2**63-1:
            raise ValueError('La cantidad debe ser un número entero positivo válido.')
        if condicion not in ('Nuevo','Operativo','Regular'):
            raise ValueError('No se puede entregar un equipo en esa condición. Selecciona Nuevo, Operativo o Regular después de revisarlo.')
        asset = self.assets.obtener_por_id(asset_id)
        if asset is None: raise ValueError('El activo ya no existe. Actualiza la lista.')
        if (asset.estado == EstadoActivo.REGULAR or condicion == 'Regular') and aceptar_regular is not True:
            raise ValueError('Este activo está en estado Regular. Confirma que revisaste su condición para continuar.')
        # fix: conservar la identidad del intento entre vista y repositorio.
        options = {} if operation_id is None else {"operation_id": operation_id}
        return self.repository.crear(Loan(asset_id=asset_id,responsable=responsable,persona_entrega=entrega,
            cantidad=int(cantidad),estado_equipo_salida=EstadoActivo(condicion),fecha_prestamo=inicio,
            fecha_vencimiento=vencimiento,observaciones=notas), **options)

    def listar(self): return self.repository.listar()
    def inventario(self): return self.assets.listar()

    def editar(self, loan_id, responsable, entrega, vence, notas, motivo, *, operation_id=None):
        current=self.repository.obtener_por_id(loan_id)
        if current is None: raise ValueError('El préstamo ya no existe.')
        options = {} if operation_id is None else {"operation_id": operation_id}
        return self.repository.actualizar(replace(current,responsable=responsable,persona_entrega=entrega,
            fecha_vencimiento=vence,observaciones=notas,motivo_edicion=motivo), **options)

    def devolver(self, loan_id, condicion, notas, *, operation_id=None):
        options = {} if operation_id is None else {"operation_id": operation_id}
        return self.repository.devolver(loan_id,condicion,notas, **options)
