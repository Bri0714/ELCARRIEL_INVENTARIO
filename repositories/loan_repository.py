from abc import ABC, abstractmethod
from models import Loan


class LoanRepository(ABC):
    # fix: identificar reintentos conservando las llamadas posicionales existentes.
    @abstractmethod
    def crear(self, prestamo: Loan, *, operation_id: str | None = None) -> Loan: ...

    @abstractmethod
    def listar(self) -> list[Loan]: ...

    @abstractmethod
    def obtener_por_id(self, loan_id: int) -> Loan | None: ...

    @abstractmethod
    def actualizar(self, prestamo: Loan, *, operation_id: str | None = None) -> Loan: ...

    @abstractmethod
    def devolver(self, loan_id: int, condicion: str, observaciones: str, *, operation_id: str | None = None) -> Loan: ...
