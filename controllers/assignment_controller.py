from dataclasses import replace

from models import Assignment, EstadoAsignacion
from repositories.asset_repository import AssetRepository
from repositories.assignment_repository import AssignmentRepository


class AssignmentController:
    def __init__(self, repository: AssignmentRepository, activos: AssetRepository):
        self.repository = repository
        self.activos = activos

    def registrar(self, asset_id, responsable, ubicacion, cantidad, fecha, observaciones):
        try:
            if not isinstance(cantidad, str) or not cantidad.strip().isdecimal():
                raise ValueError
            unidades = int(cantidad)
        except ValueError:
            raise ValueError("La cantidad debe ser un número entero positivo.") from None
        return self.repository.crear(Assignment(
            asset_id=asset_id, responsable=responsable, ubicacion=ubicacion,
            cantidad=unidades, fecha_asignacion=fecha, observaciones=observaciones,
        ))

    def cerrar(self, assignment_id, estado):
        actual = self.repository.obtener_por_id(assignment_id)
        if actual is None:
            raise ValueError("La asignación ya no existe.")
        return self.repository.actualizar(replace(actual, estado=EstadoAsignacion(estado)))

    def listar(self):
        return self.repository.listar()

    def inventario(self):
        return self.activos.listar()
