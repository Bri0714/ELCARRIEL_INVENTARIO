"""
Modelos de dominio de la aplicación Inventario de Sistemas.

Este módulo contiene únicamente las estructuras y reglas propias
de los datos del inventario.
"""

from dataclasses import asdict, dataclass, field
from datetime import date
from enum import Enum, StrEnum


# ============================================================
# CATEGORÍAS DE LOS ACTIVOS
# ============================================================

class CategoriaActivo(Enum):
    """
    Categorías permitidas para los elementos del inventario.

    Cada categoría contiene dos datos:

    1. descripcion:
       Nombre que verá el usuario en la aplicación.

    2. prefijo:
       Abreviatura utilizada posteriormente para construir
       automáticamente el código del activo.

    """

    COMPUTADORES = ("Computadores", "PC")
    IMPRESORAS_ESCANERES = ("Impresoras y escáneres", "IMP")
    PERIFERICOS = ("Periféricos", "PER")
    CABLES_ADAPTADORES = ("Cables y adaptadores", "CAB")
    REDES = ("Redes", "RED")
    ALMACENAMIENTO = ("Almacenamiento", "ALM")
    ENERGIA_UPS = ("Energía y UPS", "UPS")
    REPUESTOS_CONSUMIBLES = ("Repuestos y consumibles", "REP")
    HERRAMIENTAS = ("Herramientas", "HER")
    AUDIOVISUALES = ("Audiovisuales", "AUD")
    OTRO = ("Otro", "OTR")

    def __init__(self,descripcion: str,prefijo: str,) -> None:
        """
        Guarda la descripción visible y el prefijo
        correspondiente a cada categoría.
        """

        self.descripcion = descripcion
        self.prefijo = prefijo

    def __str__(self) -> str:
        """
        Permite mostrar directamente la descripción
        de la categoría cuando se convierte a texto.
        """

        return self.descripcion

# categoria_redes = CategoriaActivo.REDES
# print(categoria_redes)
# print(categoria_redes.prefijo)


# ============================================================
# UNIDADES DE MEDIDA
# ============================================================

class UnidadActivo(StrEnum):
    """
    Unidades disponibles para expresar la cantidad o stock.
    """

    UNIDAD = "Unidad"
    METRO = "Metro"
    ROLLO = "Rollo"
    CAJA = "Caja"
    PAQUETE = "Paquete"
    PAR = "Par"
    JUEGO = "Juego"

# und_metro = UnidadActivo.METRO
# print(und_metro)


# ============================================================
# ESTADOS DEL ACTIVO
# ============================================================

class EstadoActivo(StrEnum):
    """
    Describe el estado físico u operativo del elemento.
    """

    NO_VERIFICADO = "No verificado"  # fix: preservar equipos cuyo funcionamiento no se ha comprobado.
    NUEVO = "Nuevo"
    OPERATIVO = "Operativo"
    REGULAR = "Regular"
    DANADO = "Dañado"
    EN_MANTENIMIENTO = "En mantenimiento"
    FUERA_SERVICIO = "Fuera de servicio"
    PARA_BAJA = "Para baja"

# est_operativo = EstadoActivo.OPERATIVO
# print(est_operativo)


# ============================================================
# DISPONIBILIDAD DEL ACTIVO
# ============================================================

class DisponibilidadActivo(StrEnum):
    """
    Describe la situación actual del elemento dentro
    del inventario.
    """

    ASIGNADO = "Asignado"
    DISPONIBLE = "Disponible"
    EN_BODEGA = "En bodega"
    EN_PRESTAMO = "En préstamo"
    EN_REPARACION = "En reparación"
    DADO_BAJA = "Dado de baja"
    EXTRAVIADO = "Extraviado"

# dsp_asignado = DisponibilidadActivo.ASIGNADO
# print(dsp_asignado)


# ============================================================
# MODELO PRINCIPAL: ASSET
# ============================================================

@dataclass
class Asset:
    """
    Representa un elemento del inventario del área de Sistemas.

    El código y el ID pueden estar inicialmente vacíos porque
    serán asignados cuando el activo se registre en la base
    de datos.
    """

    # --------------------------------------------------------
    # DATOS OBLIGATORIOS
    # --------------------------------------------------------

    categoria: CategoriaActivo

    descripcion: str


    # --------------------------------------------------------
    # INFORMACIÓN TÉCNICA
    # --------------------------------------------------------

    marca: str = ""

    modelo: str = ""

    serial: str = ""


    # --------------------------------------------------------
    # STOCK
    # --------------------------------------------------------

    cantidad: int = 0

    unidad: UnidadActivo = UnidadActivo.UNIDAD


    # --------------------------------------------------------
    # ESTADO DEL ELEMENTO
    # --------------------------------------------------------

    estado: EstadoActivo = EstadoActivo.OPERATIVO

    disponibilidad: DisponibilidadActivo = (
        DisponibilidadActivo.DISPONIBLE
    )


    # --------------------------------------------------------
    # UBICACIÓN Y RESPONSABILIDAD
    # --------------------------------------------------------

    ubicacion: str = ""

    responsable: str = ""

    observaciones: str = ""


    # --------------------------------------------------------
    # FECHA
    # --------------------------------------------------------

    fecha_registro: str = field(
        default_factory=lambda: date.today().isoformat()
    )


    # --------------------------------------------------------
    # DATOS GENERADOS POR EL SISTEMA
    # --------------------------------------------------------

    id: int | None = None

    codigo: str | None = None


    # ========================================================
    # VALIDACIONES DEL MODELO
    # ========================================================

    def __post_init__(self) -> None:
        """
        Se ejecuta automáticamente después de crear
        una instancia de Asset.

        Aquí normalizamos textos y comprobamos las reglas
        básicas que siempre deben cumplirse.
        """

        # ----------------------------------------------------
        # NORMALIZACIÓN DE TEXTOS
        # ----------------------------------------------------

        self.descripcion = self.descripcion.strip()

        self.marca = self.marca.strip()

        self.modelo = self.modelo.strip()

        self.serial = self.serial.strip()

        self.ubicacion = self.ubicacion.strip()

        self.responsable = self.responsable.strip()

        self.observaciones = self.observaciones.strip()


        # ----------------------------------------------------
        # VALIDACIÓN DE DESCRIPCIÓN
        # ----------------------------------------------------

        if not self.descripcion:
            raise ValueError(
                "La descripción del activo es obligatoria."
            )


        # ----------------------------------------------------
        # VALIDACIÓN DE CATEGORÍA
        # ----------------------------------------------------

        if not isinstance(
            self.categoria,
            CategoriaActivo,
        ):
            raise TypeError(
                "La categoría indicada no es válida."
            )


        # ----------------------------------------------------
        # VALIDACIÓN DE UNIDAD
        # ----------------------------------------------------

        if not isinstance(
            self.unidad,
            UnidadActivo,
        ):
            raise TypeError(
                "La unidad indicada no es válida."
            )


        # ----------------------------------------------------
        # VALIDACIÓN DE ESTADO
        # ----------------------------------------------------

        if not isinstance(
            self.estado,
            EstadoActivo,
        ):
            raise TypeError(
                "El estado indicado no es válido."
            )


        # ----------------------------------------------------
        # VALIDACIÓN DE DISPONIBILIDAD
        # ----------------------------------------------------

        if not isinstance(
            self.disponibilidad,
            DisponibilidadActivo,
        ):
            raise TypeError(
                "La disponibilidad indicada no es válida."
            )


        # ----------------------------------------------------
        # VALIDACIÓN DE CANTIDAD
        # ----------------------------------------------------

        if isinstance(self.cantidad, bool) or not isinstance(  # fix: un valor lógico no es stock.
            self.cantidad,
            int,
        ):
            raise TypeError(
                "La cantidad debe ser un número entero."
            )

        if self.cantidad > 2**63 - 1:  # fix: límite de un entero SQLite.
            raise ValueError("La cantidad supera el máximo permitido (9223372036854775807).")

        if self.cantidad < 0:
            raise ValueError(
                "La cantidad del activo no puede ser negativa."
            )


        # ----------------------------------------------------
        # NORMALIZACIÓN DEL CÓDIGO
        # ----------------------------------------------------

        # Un activo nuevo puede no tener código todavía.
        # Cuando ya existe, garantizamos que quede limpio
        # y en mayúsculas.

        if self.codigo is not None:
            self.codigo = self.codigo.strip().upper()


        # ----------------------------------------------------
        # FECHA
        # ----------------------------------------------------

        # Si por alguna razón se recibe una cadena vacía,
        # usamos automáticamente la fecha actual.

        if not self.fecha_registro:
            self.fecha_registro = (
                date.today().isoformat()
            )


    # ========================================================
    # CONSTRUCCIÓN DEL CÓDIGO
    # ========================================================

    def construir_codigo(
        self,
        consecutivo: int,
    ) -> str:
        """
        Construye el código empresarial del activo utilizando
        la categoría y un consecutivo recibido.

        Ejemplo:

            categoria = Computadores
            consecutivo = 3

            resultado:
            TIC-PC-003
        """

        if not isinstance(
            consecutivo,
            int,
        ):
            raise TypeError(
                "El consecutivo debe ser un número entero."
            )

        if consecutivo <= 0:
            raise ValueError(
                "El consecutivo debe ser mayor que cero."
            )

        return (
            f"TIC-"
            f"{self.categoria.prefijo}-"
            f"{consecutivo:03d}"
        )


    # ========================================================
    # CONVERSIÓN A DICCIONARIO
    # ========================================================

    def to_dict(
        self,
    ) -> dict[str, object]:
        """
        Convierte el Asset en un diccionario sencillo.

        Será útil posteriormente cuando el repositorio
        necesite guardar la información en la base de datos.
        """

        datos = asdict(self)

        # CategoriaActivo no es un StrEnum porque contiene
        # descripción y prefijo, por eso usamos descripcion.
        datos["categoria"] = (
            self.categoria.descripcion
        )

        datos["unidad"] = (
            self.unidad.value
        )

        datos["estado"] = (
            self.estado.value
        )

        datos["disponibilidad"] = (
            self.disponibilidad.value
        )

        return datos

# activo1 = Asset(
#     CategoriaActivo.COMPUTADORES,
#     "computador de escritorio",
#     "janus",
#     "MB003",
#     "12233366655599988",
#     5,
#     UnidadActivo.UNIDAD,
#     EstadoActivo.OPERATIVO,
#     DisponibilidadActivo.EN_BODEGA,
#     "Sistemas",
#     "Area de sistemas",
#     "Equipo en buen estado , nuevo y empacado de caja "
# )

# inventario = [activo1]
# resultado = [elemento for elemento in inventario] if inventario else "no se ha cargado nada en el inventario"
# print(resultado)

#====================================================
# MODELO DE ASIGNACIONES
#====================================================

class EstadoAsignacion(StrEnum):
    CERRADA_POR_BAJA = "Cerrada por baja"
    ACTIVA = "Activa"
    DEVUELTA = "Devuelta"
    CANCELADA = "Cancelada"


@dataclass(frozen=True)
class Assignment:
    asset_id: int
    responsable: str
    codigo: str | None = None
    ubicacion: str = ""
    cantidad: int = 1
    observaciones: str = ""
    fecha_asignacion: str = field(default_factory=lambda: date.today().isoformat())
    estado: EstadoAsignacion = EstadoAsignacion.ACTIVA
    id: int | None = None
    fecha_cierre: str | None = None

    def __post_init__(self):
        for campo in ("responsable", "ubicacion", "observaciones"):
            valor = getattr(self, campo)
            if not isinstance(valor, str):
                raise ValueError(f"El campo {campo} debe contener texto.")
            object.__setattr__(self, campo, valor.strip())
        if not self.responsable:
            raise ValueError("Indica el responsable de la asignación.")
        for valor, nombre in ((self.asset_id, "activo"), (self.cantidad, "cantidad")):
            if type(valor) is not int or not 1 <= valor <= 2**63 - 1:
                raise ValueError(f"El valor de {nombre} debe ser un entero positivo válido.")
        try:
            fecha = date.fromisoformat(self.fecha_asignacion)
        except (TypeError, ValueError):
            raise ValueError("Escribe la fecha en formato AAAA-MM-DD.") from None
        if fecha.isoformat() != self.fecha_asignacion or fecha > date.today():
            raise ValueError("Indica una fecha de entrega válida, hasta hoy.")
        if not isinstance(self.estado, EstadoAsignacion):
            raise ValueError("Estado de asignación inválido.")

    @staticmethod
    def construir_codigo(consecutivo: int) -> str:
        return f"ASG-{consecutivo:06d}"

    def to_dict(self):
        return asdict(self) | {"estado": self.estado.value}
    





class EstadoPrestamo(StrEnum):  # fix: estados explícitos con vencimiento persistido.
    ACTIVO = "Activo"
    VENCIDO = "Vencido"
    ENTREGADO = "Entregado"


@dataclass(frozen=True)
class Loan:  # fix: entidad de dominio para préstamo temporal.
    asset_id: int
    responsable: str
    persona_entrega: str
    cantidad: int
    estado_equipo_salida: EstadoActivo
    fecha_prestamo: str
    fecha_vencimiento: str
    observaciones: str = ""
    codigo: str | None = None
    estado: EstadoPrestamo = EstadoPrestamo.ACTIVO
    fecha_devolucion: str | None = None
    estado_equipo_retorno: EstadoActivo | None = None
    id: int | None = None
    motivo_edicion: str = ""

    def __post_init__(self):
        for campo in ("responsable", "persona_entrega", "observaciones", "motivo_edicion"):
            value = getattr(self, campo)
            if not isinstance(value, str) or not value.strip():
                if campo in ("responsable", "persona_entrega"):
                    raise ValueError("Indica quién recibe el activo y quién lo entrega.")
            else:
                object.__setattr__(self, campo, value.strip())
        if type(self.asset_id) is not int or self.asset_id <= 0:
            raise ValueError("Selecciona un activo válido.")
        if type(self.cantidad) is not int or self.cantidad <= 0:
            raise ValueError("La cantidad debe ser un entero positivo.")
        try:
            inicio = date.fromisoformat(self.fecha_prestamo)
            vencimiento = date.fromisoformat(self.fecha_vencimiento)
        except (TypeError, ValueError):
            raise ValueError("Revisa las fechas. Usa el formato AAAA-MM-DD.") from None
        if vencimiento < inicio:
            raise ValueError("La fecha prevista de devolución no puede ser anterior al préstamo.")
        if inicio > date.today():
            raise ValueError("La fecha del préstamo no puede ser futura.")
        if not isinstance(self.estado_equipo_salida, EstadoActivo):
            raise ValueError("Selecciona una condición física válida para la salida.")
        if not isinstance(self.estado, EstadoPrestamo):
            raise ValueError("El estado del préstamo no es válido.")

    def to_dict(self):
        return {k: (v.value if isinstance(v, StrEnum) else v)
                for k, v in self.__dict__.items()}


@dataclass(frozen=True)
class Assignment:
    asset_id: int
    responsable: str
    codigo: str | None = None
    ubicacion: str = ""
    cantidad: int = 1
    observaciones: str = ""
    fecha_asignacion: str = field(default_factory=lambda: date.today().isoformat())
    estado: EstadoAsignacion = EstadoAsignacion.ACTIVA
    id: int | None = None
    fecha_cierre: str | None = None

    def __post_init__(self):
        for campo in ("responsable", "ubicacion", "observaciones"):
            valor = getattr(self, campo)
            if not isinstance(valor, str):
                raise ValueError(f"El campo {campo} debe contener texto.")
            object.__setattr__(self, campo, valor.strip())
        if not self.responsable:
            raise ValueError("Indica el responsable de la asignación.")
        for valor, nombre in ((self.asset_id, "activo"), (self.cantidad, "cantidad")):
            if type(valor) is not int or not 1 <= valor <= 2**63 - 1:
                raise ValueError(f"El valor de {nombre} debe ser un entero positivo válido.")
        try:
            fecha = date.fromisoformat(self.fecha_asignacion)
        except (TypeError, ValueError):
            raise ValueError("Escribe la fecha en formato AAAA-MM-DD.") from None
        if fecha.isoformat() != self.fecha_asignacion or fecha > date.today():
            raise ValueError("Indica una fecha de entrega válida, hasta hoy.")
        if not isinstance(self.estado, EstadoAsignacion):
            raise ValueError("Estado de asignación inválido.")

    @staticmethod
    def construir_codigo(consecutivo: int) -> str:
        return f"ASG-{consecutivo:06d}"

    def to_dict(self):
        return asdict(self) | {"estado": self.estado.value}
