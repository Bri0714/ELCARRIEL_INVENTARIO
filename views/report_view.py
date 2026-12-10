"""Vista previa manual y exportación del mismo conjunto consultado."""
import asyncio
import logging

import flet as ft
import flet_datatable2 as fdt

from controllers.report_controller import ReportController


class ReportView:
    PAGE_SIZE = 25

    # fix: dirigir la vista previa y el PDF al controlador.
    def __init__(self, page: ft.Page, controller: ReportController):
        self.page = page
        self.controller = controller
        self.report = None
        self.index = 0
        self.busy = False
        self.start = ft.TextField(label="Vencimiento desde", hint_text="AAAA-MM-DD")
        self.end = ft.TextField(label="Vencimiento hasta", hint_text="AAAA-MM-DD")
        self.person = ft.TextField(label="Responsable (contiene)", max_length=200)
        self.code = ft.TextField(label="Código exacto del préstamo o activo", max_length=64)
        self.search = ft.FilledButton("Generar vista previa", icon=ft.Icons.SEARCH, on_click=self._search)
        self.export = ft.FilledButton("Guardar PDF", icon=ft.Icons.PICTURE_AS_PDF, on_click=self._export, disabled=True)
        self.message = ft.Text("Aplica los filtros para generar la vista previa.")
        self.summary, self.filters, self.caption = ft.Text(), ft.Text(), ft.Text()
        self.previous = ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="Página anterior", on_click=self._previous, disabled=True)
        self.next = ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="Página siguiente", on_click=self._next, disabled=True)
        self.preview = ft.Container()

    def build(self):
        fields = (self.start,self.end,self.person,self.code)
        for field in fields:
            field.col = {"xs":12,"md":6}
            field.on_change = self._invalidate
        return ft.Column([
            ft.Text("Reportes",size=28,weight=ft.FontWeight.BOLD),
            ft.Text("Préstamos vencidos pendientes de devolución",size=19,weight=ft.FontWeight.BOLD),
            ft.ResponsiveRow(list(fields),spacing=20,run_spacing=12),
            ft.Row([self.search,self.export],wrap=True,spacing=16),
            self.message,self.filters,self.summary,self.preview,
            ft.Row([self.previous,self.caption,self.next]),
        ],expand=True,scroll=ft.ScrollMode.AUTO,spacing=16)

    async def _invalidate(self, event):
        self.report = None
        self.export.disabled = True
        self.message.value = "Los filtros cambiaron. Genera una vista previa nueva."
        self._render()
        self.page.update()

    async def _search(self, event):
        if self.busy:
            return
        self._set_busy(True)
        self.message.value = "Consultando préstamos…"
        self.page.update()
        try:
            self.report = await asyncio.to_thread(self.controller.preview_overdue_loans, *(field.value or "" for field in (
                self.start,self.end,self.person,self.code)))
            self.index = 0
            self.message.value = ("Vista previa lista." if self.report.rows else
                                  "No hay préstamos vencidos pendientes para estos filtros.")
        except ValueError as error:
            self.report = None
            self.message.value = str(error)
        except Exception:
            logging.exception("No se pudo consultar el reporte")
            self.report = None
            self.message.value = "No se pudo consultar el reporte. Vuelve a intentarlo."
        finally:
            self._set_busy(False)
            self._render()
            self.page.update()

    def _set_busy(self, busy):
        self.busy = busy
        self.search.disabled = busy
        self.export.disabled = busy or self.report is None
        for field in (self.start,self.end,self.person,self.code):
            field.disabled = busy

    def _render(self):
        report = self.report
        if report is None:
            self.summary.value = self.filters.value = self.caption.value = ""
            self.preview.content = None
            self.previous.disabled = self.next.disabled = True
            return
        self.summary.value = "  ·  ".join(f"{label}: {value}" for label,value in report.metrics)
        self.filters.value = "  |  ".join(report.filters)
        offset = self.index * self.PAGE_SIZE
        self.caption.value = f"Página {self.index+1}" if report.rows else ""
        self.previous.disabled = self.index == 0
        self.next.disabled = offset + self.PAGE_SIZE >= len(report.rows)
        self.preview.content = fdt.DataTable2(
            height=340,min_width=sum(col.width+18 for col in report.columns),
            fixed_top_rows=1,visible_horizontal_scroll_bar=True,visible_vertical_scroll_bar=True,
            columns=[fdt.DataColumn2(label=ft.Text(col.label),fixed_width=col.width+18) for col in report.columns],
            rows=[fdt.DataRow2(cells=[ft.DataCell(ft.Text(value,tooltip=value)) for value in row],
                              specific_row_height=64) for row in report.rows[offset:offset+self.PAGE_SIZE]],
            heading_row_color="#4C2914",heading_text_style=ft.TextStyle(color=ft.Colors.WHITE),
            empty=ft.Text("Sin resultados."),
        ) if report.rows else None

    async def _previous(self,event):
        if self.report and self.index:
            self.index -= 1
            self._render()
            self.page.update()

    async def _next(self,event):
        if self.report and not self.next.disabled:
            self.index += 1
            self._render()
            self.page.update()

    async def _export(self,event):
        report = self.report
        if self.busy or report is None:
            return
        self._set_busy(True)
        self.page.update()
        try:
            data = await asyncio.to_thread(self.controller.export_pdf, report)
            result = await ft.FilePicker().save_file(
                dialog_title="Guardar informe de préstamos vencidos",
                file_name=f"Prestamos_vencidos_{report.generated:%Y-%m-%d}.pdf",
                file_type=ft.FilePickerFileType.CUSTOM,allowed_extensions=["pdf"],src_bytes=data)
            self.message.value = "PDF guardado." if result else "Exportación cancelada."
        except ModuleNotFoundError:
            self.message.value = "Falta el componente de PDF. Solicita la instalación a Sistemas."
        except Exception:
            logging.exception("No se pudo guardar el reporte PDF")
            self.message.value = "No se pudo guardar el PDF. Revisa la carpeta e inténtalo de nuevo."
        finally:
            self._set_busy(False)
            self.page.update()
