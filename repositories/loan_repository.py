from abc import ABC, abstractmethod
from models import Loan


class LoanRepository(ABC):
    @abstractmethod
    def crear(self, prestamo: Loan) -> Loan: ...

    @abstractmethod
    def listar(self) -> list[Loan]: ...

    @abstractmethod
    def obtener_por_id(self, loan_id: int) -> Loan | None: ...

    @abstractmethod
    def actualizar(self, prestamo: Loan) -> Loan: ...

    @abstractmethod
    def devolver(self, loan_id: int, condicion: str, observaciones: str) -> Loan: ...
