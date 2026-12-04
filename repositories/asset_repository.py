"""
Contrato de persistencia para el módulo Asset.

Este archivo define qué operaciones necesita la aplicación
para trabajar con activos.
"""

from abc import ABC, abstractmethod

from models import Asset


class AssetRepository(ABC):
    """
    Contrato que debe cumplir cualquier repositorio
    encargado de almacenar activos.

    El controlador trabajará contra esta abstracción
    y no directamente contra SQLite.
    """

    @abstractmethod
    def crear(
        self,
        asset: Asset,
        *, operation_id: str | None = None,  # fix: identificar reintentos de la misma solicitud.
    ) -> Asset:
        """
        Guarda un nuevo activo y devuelve el activo
        con su ID y código ya asignados.
        """

        raise NotImplementedError


    @abstractmethod
    def listar(
        self,
    ) -> list[Asset]:
        """
        Devuelve todos los activos registrados.
        """

        raise NotImplementedError


    @abstractmethod
    def obtener_por_id(
        self,
        asset_id: int,
    ) -> Asset | None:
        """
        Busca un activo por su identificador interno.

        Devuelve None cuando no existe.
        """

        raise NotImplementedError


    @abstractmethod
    def obtener_por_codigo(
        self,
        codigo: str,
    ) -> Asset | None:
        """
        Busca un activo mediante su código empresarial.

        Ejemplo:
        TIC-PC-001
        """

        raise NotImplementedError


    @abstractmethod
    def existe_codigo(
        self,
        codigo: str,
    ) -> bool:
        """
        Indica si ya existe el código proporcionado.

        Esta validación será complementaria a la restricción
        UNIQUE que posteriormente tendrá la base de datos.
        """

        raise NotImplementedError


    @abstractmethod
    def obtener_consecutivos_categoria(
        self,
        prefijo: str,
    ) -> list[int]:
        """
        Devuelve los números utilizados actualmente
        por una categoría.

        Ejemplo:

            TIC-PC-001
            TIC-PC-002
            TIC-PC-004

        devolvería:

            [1, 2, 4]

        Con esta información podremos determinar
        posteriormente que el primer número libre es 3.
        """

        raise NotImplementedError


    @abstractmethod
    def actualizar(
        self,
        asset: Asset,
        *, operation_id: str | None = None,  # fix: conservar trazabilidad en actualizaciones.
    ) -> Asset:
        """
        Actualiza los datos de un activo existente.

        El ID y el código identifican al activo y no deben
        regenerarse en una edición normal.
        """

        raise NotImplementedError