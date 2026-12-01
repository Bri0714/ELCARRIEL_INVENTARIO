"""
Vista encargada de mostrar los activos
registrados en el inventario.
"""

import flet as ft
import flet_datatable2 as fdt
# arvhivo ayuda para generar informe de excel organizado 
from services.asset_excel_service import (
    AssetExcelService
)
import time
from datetime import datetime
import asyncio
import logging
from textwrap import TextWrapper  # fix: contar líneas de cada celda, incluidos los saltos explícitos.
from controllers.asset_controller import AssetController
from views.asset_action_dialog import abrir_accion
from views.table_pager import TablePager


class AssetListView:
    """
    Vista para consultar los activos registrados.

    Esta vista:
    - Solicita los activos al Controller.
    - Los transforma en filas visuales.
    - Los muestra usando DataTable2.
    """

    def __init__(
        self,
        page: ft.Page,
        controller: AssetController,
    ) -> None:

        self.page = page
        self.controller = controller
        self.activos = []
        self._cache_filas = {}
        self._filtrados = []
        self.paginador = TablePager(self._pagina)
        self.excel_service = (
            AssetExcelService()
        )

        # ====================================================
        # INFORMACIÓN GENERAL
        # ====================================================

        self.total_registros = ft.Text(
            "0 activos registrados"
        )

        self.boton_actualizar = ft.IconButton(
            icon=ft.Icons.REFRESH,
            tooltip="Actualizar inventario",
            on_click=self._actualizar,
        )

        # BOTON PARA GENERAR EXCEL CON EL REGISTRO DE ASSET

        self.boton_exportar = ft.FilledButton(
            content="Exportar a Excel",
            icon = ft.Icons.DOWNLOAD,
            bgcolor = ft.Colors.GREEN_700,
            color=ft.Colors.WHITE,
            on_click=self._exportar_excel,
        )

        # MENSAJE DE EXPORTACIÓN 

        self.mensaje_exportacion = ft.Text(
            size=20
        )

        # ====================================================
        # BUSCADOR
        # =====================================================

        self.buscador = ft.TextField(
            hint_text="Buscar por código , categoría o elemento ...",
            prefix_icon=ft.Icons.SEARCH,
            width=600,
            on_change=self._buscar,
        )

        # ====================================================
        # TABLA DE ACTIVOS
        # ====================================================

        self.tabla = fdt.DataTable2(
            expand=True,

            # La tabla tiene muchas columnas, por eso
            # necesitamos permitir un ancho mínimo amplio.
            min_width=1800,
            column_spacing=24,  # fix: usar el mismo margen al calcular la altura de las filas.
            horizontal_margin=16,
            # min_height=1800,

            # Mantiene fija la fila de encabezados.
            fixed_top_rows=1,

            # Mantiene fija la primera columna.
            fixed_left_columns=1,

            # Mostramos las barras de desplazamiento.
            visible_horizontal_scroll_bar=True,
            visible_vertical_scroll_bar=True,

            # Estilo del encabezado.
            # heading_row_color=(
            #     ft.Colors.BLUE_GREY_900
            # ),
            
            
            heading_row_color=ft.Colors.with_opacity(0.8, "#4C2914"),

            heading_text_style=ft.TextStyle(
                color=ft.Colors.WHITE,
                weight=ft.FontWeight.BOLD,
            ),

            # =================================================
            # COLUMNAS
            # =================================================

            columns=[
                fdt.DataColumn2(
                    label=ft.Text("Código"),
                    fixed_width=130,
                ),

                fdt.DataColumn2(label=ft.Text("Acciones"), fixed_width=132),  # fix: acciones junto al código.
                fdt.DataColumn2(
                    label=ft.Text("Categoría"),
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Descripción"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=300,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Marca"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Modelo"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Serial"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Cantidad"),
                    fixed_width=150,
                    numeric=True,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Unidad"),
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Estado"),
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Disponibilidad"),
                    fixed_width=170,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Ubicación"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Responsable"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=150,
                ),

                fdt.DataColumn2(
                    label=ft.Text("Observaciones"),
                    size=fdt.DataColumnSize.L,
                    fixed_width=500,
                    # fixed_height=180
                ),

                fdt.DataColumn2(
                    label=ft.Text("Fecha registro"),
                    fixed_width=150,
                ),
            ],

            # Al principio la tabla está vacía.
            # Las filas se cargan desde el Controller.
            rows=[],

            # Mensaje mostrado si no existen registros.
            empty=ft.Text(
                "No hay activos registrados."
            ),
        )

    # ========================================================
    # CONSTRUCCIÓN DE LA VISTA
    # ========================================================

    def build(
        self,
    ) -> ft.Control:
        """
        Construye y devuelve la pantalla completa
        del inventario.
        """

        # Antes de mostrar la vista cargamos
        # los activos existentes.
        self._cargar_activos()

        return ft.Column(
            controls=[

                # ============================================
                # ENCABEZADO
                # ============================================

                ft.Row(
                    controls=[

                        ft.Column(
                            controls=[
                                ft.Text(
                                    "Inventario de activos",
                                    size=28,
                                    weight=ft.FontWeight.BOLD,
                                ),

                                self.total_registros,
                            ],
                        ),
                    ],
                ),

                # Buscador
                ft.Row(
                    controls=[
                        self.buscador,
                        self.boton_exportar,
                        self.boton_actualizar
                    ],
                    wrap=True,
                ),

                self.mensaje_exportacion,

                ft.Divider(),

                # ============================================
                # TABLA
                # ============================================

                ft.Container(
                    content=self.tabla,
                    expand=True,
                ),
                self.paginador.control,
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            expand=True,
            spacing=25,
        )

    # ========================================================
    # CARGAR ACTIVOS
    # ========================================================

    def _cargar_activos(
        self,
    ) -> None:
        """
        Solicita al Controller todos los activos
        registrados y reconstruye las filas de la tabla.
        """
        
        try:  # fix: permitir reintentar la consulta desde Inventario.
            self.activos = self.controller.listar()
        except Exception:
            logging.exception("Error al consultar el inventario")
            self.mensaje_exportacion.value = "No se pudo consultar el inventario. Pulsa Actualizar."
            return
        self.mensaje_exportacion.value = ""

        self._cache_filas = {a.id: self._cache_filas[a.id] for a in self.activos
                             if a.id in self._cache_filas and self._cache_filas[a.id][0] == a}
        self._mostrar_activos(
            self.activos
        )


    # =================================================================
    # FUNCION PARA MOSTRAR TODOS LOS ACTIVOS O LOS QUE SE VAN FILTRANDO 
    # =================================================================

    def _mostrar_activos(self, activos:list):

        self._filtrados = activos
        self.paginador.numero = 0
        self._dibujar_pagina()

        cantidad = len(self.activos)

        if cantidad == 1:
            self.total_registros.value = (
                "1 activo registrado"
            )

        else:
            self.total_registros.value = (
                f"{cantidad} activos registrados"
            )

    # =======================================================
    #   BUSCADOR
    # ========================================================

    def _pagina(self):
        self._dibujar_pagina()
        self.page.update()

    def _dibujar_pagina(self):
        # fix: conservar las filas vigentes y construir solo la página solicitada.
        filas = []
        for activo in self.paginador.seleccionar(self._filtrados):
            if activo.id not in self._cache_filas:
                self._cache_filas[activo.id] = (activo, self._crear_fila(activo))
            filas.append(self._cache_filas[activo.id][1])
        if tuple(map(id, filas)) != tuple(map(id, self.tabla.rows)):
            self.tabla.rows = filas

    def _buscar(self,event) -> None:
        """
        Filtra los activos por:

        - Código
        - Categoría
        - Descripción / elemento
        """

        texto = (
            event.control.value
            or ""
        ).strip().lower()

        # Si el buscador está vacío,
        # mostramos nuevamente todos los activos.
        if not texto:

            self._mostrar_activos(
                self.activos
            )

            self.page.update()

            return

        activos_filtrados = [

            asset

            for asset in self.activos

            if (
                texto in (
                    asset.codigo or ""
                ).lower()

                or texto in (
                    asset.categoria.descripcion
                ).lower()

                or texto in (
                    asset.descripcion
                ).lower()
            )
        ]

        self._mostrar_activos(
            activos_filtrados
        )

        self.page.update()
    # ========================================================
    # CREAR FILA
    # ========================================================

    def _crear_fila(
        self,
        asset,
    ) -> fdt.DataRow2:
        """
        Convierte un objeto Asset en una fila
        visual de DataTable2.
        """

        fila = fdt.DataRow2(
            cells=[

                # Código
                ft.DataCell(
                    ft.Text(
                        asset.codigo or ""
                    )
                ),

                # Categoría
                ft.DataCell(
                    ft.Text(
                        asset.categoria.descripcion
                    )
                ),

                # Descripción
                ft.DataCell(
                    self._texto_celda(
                        asset.descripcion
                    )
                ),

                # Marca
                ft.DataCell(
                    self._texto_celda(
                        asset.marca
                    )
                ),

                # Modelo
                ft.DataCell(
                    self._texto_celda(
                        asset.modelo
                    )
                ),

                # Serial
                ft.DataCell(
                    self._texto_celda(
                        asset.serial
                    )
                ),

                # Cantidad
                ft.DataCell(
                    ft.Text(
                        str(asset.cantidad)
                    )
                ),

                # Unidad
                ft.DataCell(
                    ft.Text(
                        asset.unidad.value
                    )
                ),

                # Estado
                ft.DataCell(
                    ft.Text(
                        asset.estado.value
                    )
                ),

                # Disponibilidad
                ft.DataCell(
                    ft.Text(
                        asset.disponibilidad.value
                    )
                ),

                # Ubicación
                ft.DataCell(
                    self._texto_celda(
                        asset.ubicacion
                    )
                ),

                # Responsable
                ft.DataCell(
                    self._texto_celda(
                        asset.responsable
                    )
                ),

                # Observaciones
                ft.DataCell(
                    self._texto_celda(
                        asset.observaciones
                    )
                ),

                # Fecha
                ft.DataCell(
                    ft.Text(
                        asset.fecha_registro
                    )
                ),
            ],
        )

        # fix: DataTable2 requiere una altura explícita para mostrar celdas multilínea.
        lineas = 1
        columnas_datos = [self.tabla.columns[0], *self.tabla.columns[2:]]
        for columna, celda in zip(columnas_datos, fila.cells):
            texto = str(celda.content.value or "")
            ancho_util = columna.fixed_width - 2 * self.tabla.horizontal_margin
            ajuste = TextWrapper(width=max(1, int(ancho_util / 10)))
            total = sum(max(1, len(ajuste.wrap(linea))) for linea in texto.split("\n"))
            lineas = max(lineas, total)
        fila.specific_row_height = max(48, 18 + 24 * lineas)
        retirado = asset.disponibilidad.value == "Dado de baja"
        fila.cells.insert(1, ft.DataCell(ft.Row([
            ft.IconButton(icon=ft.Icons.EDIT, tooltip="Editar activo", disabled=retirado,
                          on_click=lambda e: abrir_accion(self.page, asset, False, self._actualizar)),
            ft.IconButton(icon=ft.Icons.INFO_OUTLINE if retirado else ft.Icons.REMOVE_CIRCLE_OUTLINE,
                          tooltip="Consultar baja" if retirado else "Dar de baja",
                          on_click=lambda e: abrir_accion(self.page, asset, True, self._actualizar)),
        ], spacing=0)))
        return fila

    # ========================================================
    # TEXTO DE CELDAS
    # ========================================================

    def _texto_celda(
        self,
        valor: str,
    ) -> ft.Text:
        """
        Crea el texto utilizado en las celdas.

        El contenido conserva sus saltos de línea.
        """

        return ft.Text(
            valor or "",
            # fix: permitir tantas líneas como necesite el contenido.
            tooltip=valor or "",
            no_wrap=False,
        )
    # ========================================================
    # ACTUALIZAR TABLA
    # ========================================================

    def _actualizar(self,event=None) -> None:

        self.buscador.value = ""

        self._cargar_activos()

        self.page.update()

    # GENERAR EXCEL 

    async def _mostrar_mensaje_exportacion(self,texto,color):

        self.mensaje_exportacion.value = texto
        self.mensaje_exportacion.color = color

        self.page.update()

        await asyncio.sleep(2)

        self.mensaje_exportacion.value = ""
        self.page.update()

    async def _exportar_excel(self,event=None) -> None:

        try:

            # ================================================
            # OBTENER ACTIVOS ACTUALIZADOS
            # ================================================

            activos = (
                self.controller.listar()
            )

            # ================================================
            # GENERAR EXCEL EN MEMORIA
            # ================================================

            contenido_excel = await asyncio.to_thread(self.excel_service.generar, activos)

            # ================================================
            # NOMBRE SUGERIDO
            # ================================================

            fecha = datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )

            nombre_archivo = (
                f"inventario_activos_{fecha}.xlsx"
            )

            # ================================================
            # ABRIR GUARDAR COMO
            # ================================================

            ruta = await ft.FilePicker().save_file(
                dialog_title=(
                    "Guardar inventario de activos"
                ),

                file_name=nombre_archivo,

                file_type=(
                    ft.FilePickerFileType.CUSTOM
                ),

                allowed_extensions=[
                    "xlsx"
                ],

                src_bytes=contenido_excel,
            )

            # ================================================
            # RESULTADO
            # ================================================

            if ruta:

                await self._mostrar_mensaje_exportacion(
                    texto=(
                        "Excel exportado correctamente."
                    ),
                    color=ft.Colors.GREEN,
                )

            else:

                await self._mostrar_mensaje_exportacion(
                    texto=(
                        "Exportación cancelada."
                    ),
                    color=ft.Colors.ORANGE,
                )

        except ValueError as error:

            await self._mostrar_mensaje_exportacion(
                texto=str(error),
                color=ft.Colors.RED,
            )

        except Exception:
            logging.exception("Error al exportar el inventario")  # fix: conservar el diagnóstico en el log.

            await self._mostrar_mensaje_exportacion(
                texto=(
                    "No fue posible exportar el Excel. Revisa la carpeta de destino."
                ),
                color=ft.Colors.RED,
            )
