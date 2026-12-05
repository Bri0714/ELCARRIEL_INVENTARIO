from dataclasses import replace

from models import Assignment, EstadoAsignacion
from repositories.asset_repository import AssetRepository
from repositories.assignment_repository import AssignmentRepository


class AssignmentController:
    def __init__(self, repository: AssignmentRepository, activos: AssetRepository):
        self.repository = repository
        self.activos = activos

    def registrar(self, asset_id, responsable, ubicacion, cantidad, fecha, observaciones, *, operation_id=None):
        try:
            if not isinstance(cantidad, str) or not cantidad.strip().isdecimal():
                raise ValueError
            unidades = int(cantidad)
        except ValueError:
            raise ValueError("La cantidad debe ser un número entero positivo.") from None
        # fix: propagar el identificador del intento del formulario.
        options = {} if operation_id is None else {"operation_id": operation_id}
        return self.repository.crear(Assignment(
            asset_id=asset_id, responsable=responsable, ubicacion=ubicacion,
            cantidad=unidades, fecha_asignacion=fecha, observaciones=observaciones,
        ), **options)

    def cerrar(self, assignment_id, estado, *, operation_id=None):
        actual = self.repository.obtener_por_id(assignment_id)
        if actual is None:
            raise ValueError("La asignación ya no existe.")
        options = {} if operation_id is None else {"operation_id": operation_id}
        return self.repository.actualizar(replace(actual, estado=EstadoAsignacion(estado)), **options)

    def listar(self):
        return self.repository.listar()

    def inventario(self):
        return self.activos.listar()
