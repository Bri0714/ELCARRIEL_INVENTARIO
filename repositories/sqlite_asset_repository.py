"""
Implementación SQLite del repositorio de Asset.
"""

import sqlite3

from database import get_connection
from models import (
    Asset,
    CategoriaActivo,
    DisponibilidadActivo,
    EstadoActivo,
    UnidadActivo,
)

from repositories.asset_repository import AssetRepository
from services.asset_history_service import AssetHistoryService


class SQLiteAssetRepository(AssetRepository):
    """
    Implementación concreta de AssetRepository
    utilizando SQLite.
    """

    # fix: inyectar auditoría sin cambiar consultas ni reglas de códigos.
    def __init__(self, history=None):
        self.history = history if history is not None else AssetHistoryService()

    # ========================================================
    # CREAR
    # ========================================================

    def crear(
        self,
        asset: Asset,
        *, operation_id: str | None = None,
    ) -> Asset:
        """
        Guarda un nuevo Asset.

        El código se genera automáticamente utilizando:

            TIC-{PREFIJO}-{CONSECUTIVO}

        Ejemplo:

            TIC-PC-001
        """

        if asset.id is not None:
            raise ValueError(
                "El activo ya tiene un ID asignado."
            )

        if asset.codigo is not None:
            raise ValueError(
                "El código de un activo nuevo debe generarse "
                "automáticamente."
            )

        # fix: alta y evento comparten conexión, bloqueo y confirmación.
        request = asset.to_dict()
        request.pop('fecha_registro', None)  # Fecha automática: no cambia un reintento al día siguiente.
        with self.history.operation('asset.create', request, operation_id) as (connection, context, replay):
            if replay is not None:
                return self._row_to_asset(self.history.replay_asset(connection, context))
            consecutivos = (
                self._obtener_consecutivos_con_connection(
                    connection,
                    asset.categoria.prefijo,
                )
            )

            siguiente = self._primer_numero_libre(
                consecutivos
            )

            codigo = asset.construir_codigo(
                siguiente
            )

            datos = asset.to_dict()

            cursor = connection.execute(
                """
                INSERT INTO assets (
                    codigo,
                    categoria,
                    descripcion,
                    marca,
                    modelo,
                    serial,
                    cantidad,
                    unidad,
                    estado,
                    disponibilidad,
                    ubicacion,
                    responsable,
                    observaciones,
                    fecha_registro
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    codigo,
                    datos["categoria"],
                    datos["descripcion"],
                    datos["marca"],
                    datos["modelo"],
                    datos["serial"],
                    datos["cantidad"],
                    datos["unidad"],
                    datos["estado"],
                    datos["disponibilidad"],
                    datos["ubicacion"],
                    datos["responsable"],
                    datos["observaciones"],
                    datos["fecha_registro"],
                ),
            )

            nuevo_id = cursor.lastrowid
            self.history.record_asset(connection, context, 'asset.created', None,
                                      self.history.asset_snapshot(connection, nuevo_id))

        asset.id = nuevo_id  # fix: publicar el ID y código solo después del commit.
        asset.codigo = codigo
        return asset


    # ========================================================
    # LISTAR
    # ========================================================

    def listar(
        self,
    ) -> list[Asset]:
        """
        Devuelve todos los activos almacenados.
        """

        with get_connection() as connection:

            rows = connection.execute(
                """
                SELECT *
                FROM assets
                ORDER BY id DESC
                """
            ).fetchall()

        return [
            self._row_to_asset(row)
            for row in rows
        ]


    # ========================================================
    # BUSCAR POR ID
    # ========================================================

    def obtener_por_id(
        self,
        asset_id: int,
    ) -> Asset | None:
        """
        Busca un Asset mediante su ID interno.
        """

        with get_connection() as connection:

            row = connection.execute(
                """
                SELECT *
                FROM assets
                WHERE id = ?
                """,
                (asset_id,),
            ).fetchone()

        if row is None:
            return None

        return self._row_to_asset(row)


    # ========================================================
    # BUSCAR POR CÓDIGO
    # ========================================================

    def obtener_por_codigo(
        self,
        codigo: str,
    ) -> Asset | None:
        """
        Busca un activo mediante su código empresarial.
        """

        codigo = codigo.strip().upper()

        with get_connection() as connection:

            row = connection.execute(
                """
                SELECT *
                FROM assets
                WHERE codigo = ?
                """,
                (codigo,),
            ).fetchone()

        if row is None:
            return None

        return self._row_to_asset(row)


    # ========================================================
    # COMPROBAR CÓDIGO
    # ========================================================

    def existe_codigo(
        self,
        codigo: str,
    ) -> bool:
        """
        Devuelve True cuando el código ya existe.
        """

        codigo = codigo.strip().upper()

        with get_connection() as connection:

            row = connection.execute(
                """
                SELECT 1
                FROM assets
                WHERE codigo = ?
                LIMIT 1
                """,
                (codigo,),
            ).fetchone()

        return row is not None


    # ========================================================
    # CONSECUTIVOS
    # ========================================================

    def obtener_consecutivos_categoria(
        self,
        prefijo: str,
    ) -> list[int]:
        """
        Obtiene los consecutivos actualmente utilizados
        por una categoría.
        """

        with get_connection() as connection:

            return (
                self._obtener_consecutivos_con_connection(
                    connection,
                    prefijo,
                )
            )


    # ========================================================
    # ACTUALIZAR
    # ========================================================

    def actualizar(
        self,
        asset: Asset,
        *, operation_id: str | None = None,
    ) -> Asset:
        """
        Actualiza un Asset existente.

        El ID y el código original se conservan.
        """

        if asset.id is None:
            raise ValueError(
                "No se puede actualizar un activo sin ID."
            )

        if asset.codigo is None:
            raise ValueError(
                "No se puede actualizar un activo sin código."
            )

        datos = asset.to_dict()

        # fix: cubrir también actualizaciones hechas mediante el repositorio público.
        with self.history.operation('asset.edit', datos, operation_id) as (connection, context, replay):
            if replay is not None:
                return self._row_to_asset(self.history.replay_asset(connection, context))
            before = self.history.asset_snapshot(connection, asset.id)
            cursor = connection.execute(
                """
                UPDATE assets

                SET
                    categoria = ?,
                    descripcion = ?,
                    marca = ?,
                    modelo = ?,
                    serial = ?,
                    cantidad = ?,
                    unidad = ?,
                    estado = ?,
                    disponibilidad = ?,
                    ubicacion = ?,
                    responsable = ?,
                    observaciones = ?,
                    fecha_registro = ?

                WHERE id = ?
                  AND codigo = ?
                """,
                (
                    datos["categoria"],
                    datos["descripcion"],
                    datos["marca"],
                    datos["modelo"],
                    datos["serial"],
                    datos["cantidad"],
                    datos["unidad"],
                    datos["estado"],
                    datos["disponibilidad"],
                    datos["ubicacion"],
                    datos["responsable"],
                    datos["observaciones"],
                    datos["fecha_registro"],
                    asset.id,
                    asset.codigo,
                ),
            )

            if cursor.rowcount == 0:
                raise ValueError(
                    "El activo que intenta actualizar no existe."
                )
            self.history.record_asset(connection, context, 'asset.edited', before,
                                      self.history.asset_snapshot(connection, asset.id))

        return asset


    # ========================================================
    # MÉTODOS INTERNOS
    # ========================================================

    def _obtener_consecutivos_con_connection(
        self,
        connection: sqlite3.Connection,
        prefijo: str,
    ) -> list[int]:
        """
        Obtiene los consecutivos utilizados por una categoría
        reutilizando una conexión que ya se encuentra abierta.
        """

        prefijo = prefijo.strip().upper()

        patron = f"TIC-{prefijo}-%"

        rows = connection.execute(
            """
            SELECT codigo
            FROM assets
            WHERE codigo LIKE ?
            """,
            (patron,),
        ).fetchall()

        consecutivos = []

        for row in rows:

            codigo = row["codigo"]

            partes = codigo.split("-")

            if len(partes) != 3:
                continue

            numero = partes[2]

            if numero.isdigit():
                consecutivos.append(
                    int(numero)
                )

        return sorted(consecutivos)


    def _primer_numero_libre(
        self,
        consecutivos: list[int],
    ) -> int:
        """
        Encuentra el primer número positivo que todavía
        no está utilizado.

        Ejemplo:

            [1, 2, 4]

        resultado:

            3
        """

        usados = set(consecutivos)

        numero = 1

        while numero in usados:
            numero += 1

        return numero


    def _row_to_asset(
        self,
        row: sqlite3.Row,
    ) -> Asset:
        """
        Convierte una fila proveniente de SQLite
        nuevamente en un objeto Asset.
        """

        categoria = self._buscar_categoria(
            row["categoria"]
        )

        return Asset(
            id=row["id"],
            codigo=row["codigo"],

            categoria=categoria,

            descripcion=row["descripcion"],

            marca=row["marca"],
            modelo=row["modelo"],
            serial=row["serial"],

            cantidad=row["cantidad"],

            unidad=UnidadActivo(
                row["unidad"]
            ),

            estado=EstadoActivo(
                row["estado"]
            ),

            disponibilidad=DisponibilidadActivo(
                row["disponibilidad"]
            ),

            ubicacion=row["ubicacion"],
            responsable=row["responsable"],
            observaciones=row["observaciones"],

            fecha_registro=row["fecha_registro"],
        )


    def _buscar_categoria(
        self,
        descripcion: str,
    ) -> CategoriaActivo:
        """
        Convierte la descripción guardada en SQLite
        nuevamente en CategoriaActivo.
        """

        for categoria in CategoriaActivo:

            if categoria.descripcion == descripcion:
                return categoria

        raise ValueError(
            f"Categoría desconocida en la base de datos: "
            f"{descripcion}"
        )