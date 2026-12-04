"""
Controlador del módulo Asset.

Su responsabilidad es recibir los datos provenientes
de la interfaz, transformarlos al formato correcto,
crear objetos Asset y solicitar al repositorio
las operaciones necesarias.
"""

from models import (
    Asset,
    CategoriaActivo,
    DisponibilidadActivo,
    EstadoActivo,
    UnidadActivo,
)

from repositories.asset_repository import AssetRepository


class AssetController:
    """
    Coordina los casos de uso relacionados con Asset o Activo
    """

    def __init__(
        self,
        repository: AssetRepository,
    ) -> None:

        self.repository = repository


    # ========================================================
    # CASO DE USO: REGISTRAR ACTIVO
    # ========================================================

    def registrar(
        self,
        categoria: str,
        descripcion: str,
        marca: str,
        modelo: str,
        serial: str,
        cantidad: str,
        unidad: str,
        estado: str,
        disponibilidad: str,
        ubicacion: str = "",
        responsable: str = "",
        observaciones: str = "",
        *, operation_id: str | None = None,
    ) -> Asset:
        """
        Recibe los valores del futuro formulario Flet,
        los valida y crea un nuevo Asset.

        Si todo está correcto, solicita al repositorio
        que lo almacene.
        """

        # ----------------------------------------------------
        # CONVERTIR CANTIDAD
        # ----------------------------------------------------

        cantidad_numero = self._convertir_cantidad(
            cantidad
        )


        # ----------------------------------------------------
        # CONVERTIR CATEGORÍA
        # ----------------------------------------------------

        categoria_enum = self._obtener_categoria(
            categoria
        )


        # ----------------------------------------------------
        # CONVERTIR UNIDAD
        # ----------------------------------------------------

        try:
            unidad_enum = UnidadActivo(
                unidad
            )

        except ValueError as error:
            raise ValueError(
                "La unidad seleccionada no es válida."
            ) from error


        # ----------------------------------------------------
        # CONVERTIR ESTADO
        # ----------------------------------------------------

        try:
            estado_enum = EstadoActivo(
                estado
            )

        except ValueError as error:
            raise ValueError(
                "El estado seleccionado no es válido."
            ) from error


        # ----------------------------------------------------
        # CONVERTIR DISPONIBILIDAD
        # ----------------------------------------------------

        try:
            disponibilidad_enum = (
                DisponibilidadActivo(
                    disponibilidad
                )
            )

        except ValueError as error:
            raise ValueError(
                "La disponibilidad seleccionada "
                "no es válida."
            ) from error


        # ----------------------------------------------------
        # CREAR MODELO
        # ----------------------------------------------------

        asset = Asset(
            categoria=categoria_enum,
            descripcion=descripcion,
            marca=marca,
            modelo=modelo,
            serial=serial,
            cantidad=cantidad_numero,
            unidad=unidad_enum,
            estado=estado_enum,
            disponibilidad=disponibilidad_enum,
            ubicacion=ubicacion,
            responsable=responsable,
            observaciones=observaciones,
        )


        # ----------------------------------------------------
        # GUARDAR
        # ----------------------------------------------------

        # fix: propagar el intento del formulario sin alterar su validación.
        if operation_id is not None:
            return self.repository.crear(asset, operation_id=operation_id)
        return self.repository.crear(asset)


    # ========================================================
    # CASO DE USO: LISTAR ACTIVOS
    # ========================================================

    def listar(
        self,
    ) -> list[Asset]:
        """
        Solicita al repositorio todos los activos registrados.
        """

        return self.repository.listar()


    # ========================================================
    # OPCIONES PARA LOS FUTUROS DROPDOWN
    # ========================================================

    def categorias(
        self,
    ) -> list[str]:
        """
        Devuelve las categorías disponibles para la vista.
        """

        return [
            categoria.descripcion
            for categoria in CategoriaActivo
        ]


    def unidades(
        self,
    ) -> list[str]:
        """
        Devuelve las unidades disponibles.
        """

        return [
            unidad.value
            for unidad in UnidadActivo
        ]


    def estados(
        self,
    ) -> list[str]:
        """
        Devuelve los estados disponibles.
        """

        return [
            estado.value
            for estado in EstadoActivo
        ]


    def disponibilidades(
        self,
    ) -> list[str]:
        """
        Devuelve las disponibilidades disponibles.
        """

        return [
            disponibilidad.value
            for disponibilidad
            in DisponibilidadActivo
        ]


    # ========================================================
    # MÉTODOS INTERNOS
    # ========================================================

    def _convertir_cantidad(
        self,
        cantidad: str,
    ) -> int:
        """
        Convierte la cantidad recibida desde el formulario
        a un número entero.
        """

        cantidad = cantidad.strip()

        if not cantidad:
            raise ValueError(
                "La cantidad es obligatoria."
            )

        try:
            cantidad_numero = int(
                cantidad
            )

        except ValueError as error:
            raise ValueError(
                "La cantidad debe ser un número entero."
            ) from error

        if cantidad_numero < 0:
            raise ValueError(
                "La cantidad no puede ser negativa."
            )

        return cantidad_numero


    def _obtener_categoria(
        self,
        descripcion: str,
    ) -> CategoriaActivo:
        """
        Convierte el texto seleccionado en el formulario
        en un CategoriaActivo.
        """

        descripcion = descripcion.strip()

        for categoria in CategoriaActivo:

            if categoria.descripcion == descripcion:
                return categoria

        raise ValueError(
            "La categoría seleccionada no es válida."
        )
