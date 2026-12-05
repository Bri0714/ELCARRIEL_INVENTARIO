from abc import ABC, abstractmethod
from models import Assignment


class AssignmentRepository(ABC):
    # fix: identificador opcional para reintentos sin duplicar eventos ni operaciones.
    @abstractmethod
    def crear(self, asignacion: Assignment, *, operation_id: str | None = None) -> Assignment: ...

    @abstractmethod
    def listar(self) -> list[Assignment]: ...

    @abstractmethod
    def obtener_por_id(self, assignment_id: int) -> Assignment | None: ...

    @abstractmethod
    def obtener_por_codigo(self, codigo: str) -> Assignment | None: ...

    def existe_codigo(self, codigo: str) -> bool:
        return self.obtener_por_codigo(codigo) is not None

    @abstractmethod
    def cantidad_asignada_activa(self, asset_id: int) -> int: ...

    @abstractmethod
    def actualizar(self, asignacion: Assignment, *, operation_id: str | None = None) -> Assignment: ...
