from datetime import date, datetime
import asyncio
import unicodedata
import logging
import sqlite3
from textwrap import wrap

import flet as ft
import flet_datatable2 as fdt

from controllers.assignment_controller import AssignmentController
from models import DisponibilidadActivo, EstadoAsignacion
from services.assignment_excel_service import AssignmentExcelService
from services.asset_request_service import AssetRequest as OperationRequest
from history_errors import HistoryError


from views.table_pager import TablePager


class AssignmentView:
    def __init__(self, page: ft.Page, controller: AssignmentController):
        self.page = page
        self.controller = controller
        # fix: reutilizar la identidad del intento hasta confirmar el guardado.
        self._history_request = OperationRequest()
        self._close_request = OperationRequest()
        self.activos = {}
        self.asignaciones = []
        self.activo = ft.Dropdown(label="Buscar activo por código o descripción",
                                  editable=True, enable_filter=True, expanded_insets=0,
                                  on_select=self._seleccionar)
        self.stock = ft.Text(visible=False)
        self.responsable = ft.TextField(label="Responsable")
        self.ubicacion = ft.TextField(label="Área / ubicación")
        self.cantidad = ft.TextField(label="Cantidad", value="1")
        self.fecha = ft.TextField(label="Fecha de entrega (AAAA-MM-DD)", value=date.today().isoformat())
        self.notas = ft.TextField(label="Observaciones", multiline=True, min_lines=2, max_lines=4)
        self.guardar = ft.FilledButton("Registrar asignación", on_click=self._guardar)
        self.mensaje = ft.Text()
        self.historial = ft.Checkbox(label="Incluir asignaciones cerradas", on_change=self._filtrar)
        self.buscar = ft.TextField(label="Buscar por responsable, elemento o código",
                                   prefix_icon=ft.Icons.SEARCH, on_change=self._filtrar)
        self.desde = ft.TextField(label="Entrega desde", hint_text="AAAA-MM-DD", width=185, on_change=self._filtrar)
        self.hasta = ft.TextField(label="Entrega hasta", hint_text="AAAA-MM-DD", width=185, on_change=self._filtrar)
        self.exportar = ft.FilledButton("Exportar a Excel", icon=ft.Icons.DOWNLOAD,
                                       bgcolor=ft.Colors.GREEN_700, color=ft.Colors.WHITE, on_click=self._exportar)
        self.resultado = ft.Text()
        self.filas_visibles = []
        self._cache_filas = {}
        self._indice = {}
        self._opciones = []
        self.paginador = TablePager(self._pagina)
        # fix: usar la tabla desplazable de Inventario con el código y la cabecera fijos.
        columnas = (
            ("Asignación", 140), ("Activo", 140), ("Elemento", 300),
            ("Responsable", 205), ("Área", 170), ("Cantidad", 100),
            ("Entrega", 140), ("Estado", 130), ("Cierre", 140),
            ("Observaciones", 440), ("Acciones", 225),
        )
        self.tabla = fdt.DataTable2(
            height=360, min_width=sum(ancho for _, ancho in columnas),
            column_spacing=24, horizontal_margin=16,
            fixed_top_rows=1, fixed_left_columns=1,
            visible_horizontal_scroll_bar=True, visible_vertical_scroll_bar=True,
            heading_row_color=ft.Colors.with_opacity(0.8, "#4C2914"),
            heading_text_style=ft.TextStyle(color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),
            columns=[fdt.DataColumn2(label=ft.Text(titulo), fixed_width=ancho)
                     for titulo, ancho in columnas],
            empty=ft.Text("Sin asignaciones para mostrar."),
        )
        self.confirmacion = ft.Row(wrap=True)
        self.pendiente = None

    def build(self):
        self._recargar()
        for campo in (self.responsable, self.ubicacion, self.cantidad, self.fecha):
            campo.col = {"xs": 12, "lg": 6}
        campos = ft.ResponsiveRow(
            [self.activo, self.stock, self.responsable, self.ubicacion,
             self.cantidad, self.fecha, self.notas],
            alignment=ft.MainAxisAlignment.START,
            spacing=24,
            run_spacing=20,
        )
        acciones = ft.Row([self.guardar, self.mensaje], wrap=True, spacing=16, run_spacing=8)
        filtros = ft.Row([self.desde, self.hasta, self.historial, self.exportar,
                          ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Actualizar asignaciones", on_click=self._actualizar)],
                         wrap=True, spacing=20, run_spacing=8)
        inventario = ft.Column([
            ft.Text("Activos asignados", size=22, weight=ft.FontWeight.BOLD),
            self.buscar, filtros, self.resultado, self.confirmacion, self.tabla, self.paginador.control,
        ], spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        return ft.Column([
            ft.Text("Asignaciones", size=28, weight=ft.FontWeight.BOLD),
            campos, acciones, ft.Divider(height=1), inventario,
        ], spacing=24, scroll=ft.ScrollMode.AUTO, expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def _recargar(self):
        try:
            activos = self.controller.inventario()
            asignaciones = self.controller.listar()
        except Exception:
            logging.exception("No se pudo cargar la vista de asignaciones")
            self.guardar.disabled = True
            self.exportar.disabled = True
            self.mensaje.value = "No se pudieron actualizar los datos. Pulsa Actualizar para reintentar."
            return
        self.guardar.disabled = False
        self.activos = {a.id: a for a in activos}
        self.asignaciones = asignaciones
        opciones = [(str(a.id), f"{a.codigo} · {a.descripcion}") for a in activos]
        if opciones != self._opciones:
            self._opciones = opciones
            self.activo.options = [ft.DropdownOption(key=k, text=t) for k, t in opciones]
        self._indice = {}
        for s in asignaciones:
            a = self.activos.get(s.asset_id)
            campos = (s.codigo, s.responsable, a.codigo if a else "", a.descripcion if a else "")
            self._indice[s.id] = tuple(self._normalizar(v or "") for v in campos)
        self._cache_filas = {s.id: self._cache_filas[s.id] for s in asignaciones if s.id in self._cache_filas}
        self._stock()
        self._tabla()

    def _stock(self):
        a = self.activos.get(int(self.activo.value)) if self.activo.value and self.activo.value.isdecimal() else None
        self.stock.visible = a is not None
        if a is None:
            self.stock.value = ""
            return
        activas = [s for s in self.asignaciones if s.asset_id == a.id and s.estado == EstadoAsignacion.ACTIVA]
        libres = a.cantidad - sum(s.cantidad for s in activas)
        if a.disponibilidad not in (DisponibilidadActivo.ASIGNADO, DisponibilidadActivo.DISPONIBLE, DisponibilidadActivo.EN_BODEGA):
            self.stock.value = f"{a.disponibilidad.value} · No disponible para asignación."
        else:
            self.stock.value = f"Disponibles para registrar: {libres} de {a.cantidad}."
            if activas:
                self.stock.value += " En uso: " + "; ".join(f"{s.responsable} ({s.ubicacion or 'sin área'}): {s.cantidad}" for s in activas)

    def _tabla(self):
        filas = []
        self.filas_visibles = []
        coincidencias = []
        self.exportar.disabled = True
        desde, hasta = (campo.value.strip() if campo.value else "" for campo in (self.desde, self.hasta))
        for limite in (desde, hasta):
            if limite:
                try:
                    if date.fromisoformat(limite).isoformat() != limite:
                        raise ValueError
                except ValueError:
                    self.tabla.rows = []
                    self.paginador.seleccionar([])
                    self.resultado.value = "Escribe la fecha completa en formato AAAA-MM-DD."
                    return
        if desde and hasta and desde > hasta:
            self.tabla.rows = []
            self.paginador.seleccionar([])
            self.resultado.value = "La fecha inicial debe ser anterior o igual a la final."
            return
        consulta = self._normalizar(self.buscar.value or "").strip()
        for s in self.asignaciones:
            if not self.historial.value and s.estado != EstadoAsignacion.ACTIVA:
                continue
            a = self.activos.get(s.asset_id)
            if consulta and not any(consulta in v for v in self._indice[s.id]):
                continue
            if (desde and s.fecha_asignacion < desde) or (hasta and s.fecha_asignacion > hasta):
                continue
            valores = (s.codigo, a.codigo if a else "", a.descripcion if a else "", s.responsable,
                       s.ubicacion, s.cantidad, s.fecha_asignacion, s.estado.value, s.fecha_cierre or "", s.observaciones)
            self.filas_visibles.append(valores)
            coincidencias.append((s, valores))
        # fix: conservar el filtro completo para Excel y montar solo la página visible.
        for s, valores in self.paginador.seleccionar(coincidencias):
            guardada = self._cache_filas.get(s.id)
            if guardada and guardada[0] == valores:
                filas.append(guardada[1])
                continue
            acciones = ft.Row()
            if s.estado == EstadoAsignacion.ACTIVA:
                for etiqueta, estado in (("Devolver", EstadoAsignacion.DEVUELTA), ("Cancelar", EstadoAsignacion.CANCELADA)):
                    acciones.controls.append(ft.TextButton(etiqueta, data=(s.id, estado), on_click=self._pedir_cierre))
            # fix: adaptar cada fila a su contenido como en la tabla de Inventario.
            celdas = []
            lineas = 1
            for valor, columna in zip(valores, self.tabla.columns):
                texto = str(valor)
                ancho = max(1, int((columna.fixed_width - 2 * self.tabla.horizontal_margin) / 10))
                lineas = max(lineas, sum(max(1, len(wrap(parte, ancho))) for parte in texto.split("\n")))
                celdas.append(ft.DataCell(ft.Text(texto, no_wrap=False, tooltip=texto)))
            celdas.append(ft.DataCell(acciones))
            filas.append(fdt.DataRow2(cells=celdas, specific_row_height=max(48, 18 + 24 * lineas)))
            self._cache_filas[s.id] = (valores, filas[-1])
        if tuple(map(id, filas)) != tuple(map(id, self.tabla.rows)):
            self.tabla.rows = filas
        self.resultado.value = f"Asignaciones encontradas: {len(coincidencias)}"
        self.exportar.disabled = not filas or self.guardar.disabled

    @staticmethod
    def _normalizar(texto):
        return "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(c))

    async def _exportar(self, event):
        filas = list(self.filas_visibles)
        if not filas:
            return
        try:
            contenido = await asyncio.to_thread(AssignmentExcelService().generar, filas)
            ruta = await ft.FilePicker().save_file(
                dialog_title="Guardar asignaciones", file_name=f"asignaciones_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
                file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["xlsx"], src_bytes=contenido)
            self.resultado.value = f"Excel exportado con {len(filas)} asignaciones." if ruta else "Exportación cancelada."
        except Exception:
            logging.exception("Error al exportar las asignaciones")
            self.resultado.value = "No se pudo exportar. Revisa los datos y el acceso a la carpeta."
        self.page.update()

    async def _seleccionar(self, event):
        self._stock()
        self.page.update()

    async def _filtrar(self, event):
        self.paginador.numero = 0
        self._pagina()

    def _pagina(self):
        self._tabla()
        self.page.update()

    async def _actualizar(self, event):
        self.mensaje.value = ""
        self._recargar()
        self.page.update()

    def _operar(self, accion):
        try:
            return accion()
        except HistoryError as error:
            logging.exception("No se pudo guardar la asignación y su historial")
            self.mensaje.value = str(error)
        except ValueError as error:
            self.mensaje.value = str(error)
        except sqlite3.OperationalError:
            logging.exception("Error de acceso al guardar una asignación")
            self.mensaje.value = "No se pudo guardar. Revisa el acceso a la base y vuelve a intentar."
        except Exception:
            logging.exception("Error al guardar una asignación")
            self.mensaje.value = "No se pudo completar la operación. Contacta a Sistemas."
        return None

    async def _guardar(self, event):
        if not self.activo.value or not self.activo.value.isdecimal():
            self.mensaje.value = "Selecciona un activo de la lista."
        else:
            payload = dict(asset_id=int(self.activo.value), responsable=self.responsable.value or "",
                           ubicacion=self.ubicacion.value or "", cantidad=self.cantidad.value,
                           fecha=self.fecha.value, observaciones=self.notas.value or "")
            nueva = self._operar(lambda: self.controller.registrar(
                **payload, operation_id=self._history_request.identify(payload)))
            if nueva:
                self.activo.value = None
                self.responsable.value = self.ubicacion.value = self.notas.value = ""
                self.cantidad.value = "1"
                self.fecha.value = date.today().isoformat()
                self._history_request.clear()  # fix: un nuevo registro recibe otro identificador.
                self.mensaje.value = f"Asignación registrada: {nueva.codigo}."
            self._recargar()
        self.page.update()

    async def _pedir_cierre(self, event):
        self.pendiente = event.control.data
        identificador, estado = self.pendiente
        s = next((a for a in self.asignaciones if a.id == identificador), None)
        if s is None:
            return
        self.confirmacion.controls = [
            ft.Text(f"{s.codigo} · {s.responsable}: confirmar cambio a {estado.value}."),
            ft.TextButton("Confirmar", on_click=self._confirmar),
            ft.TextButton("Volver", on_click=self._descartar)]
        self.page.update()

    async def _descartar(self, event):
        self.pendiente = None
        self.confirmacion.controls = []
        self.page.update()

    async def _confirmar(self, event):
        if self.pendiente:
            identificador, estado = self.pendiente
            # fix: conservar la confirmación y el token si el guardado falla.
            payload = dict(assignment_id=identificador, estado=estado)
            cerrada = self._operar(lambda: self.controller.cerrar(
                **payload, operation_id=self._close_request.identify(payload)))
            if cerrada:
                self.pendiente = None
                self.confirmacion.controls = []
                self._close_request.clear()
                self.mensaje.value = f"{cerrada.codigo}: {cerrada.estado.value}."
            self._recargar()
        self.page.update()
