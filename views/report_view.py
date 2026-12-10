"""Vista previa manual y exportación del mismo conjunto consultado."""
import asyncio
import logging
from textwrap import wrap

import flet as ft
import flet_datatable2 as fdt

from controllers.report_controller import ReportController
from services.ollama_report_client import OllamaReportError
from views.conversation_report_view import ConversationReportView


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
        self.question = ft.TextField(
            label="Solicitud al asistente local",
            hint_text="Ej.: préstamos que vencieron el mes pasado y siguen pendientes",
            max_length=1000,
            on_submit=self._propose,
        )
        self.interpret = ft.OutlinedButton("Proponer filtros", icon=ft.Icons.AUTO_AWESOME, on_click=self._propose)
        self.assistant_message = ft.Text()
        self.interpreting = False
        self.chat = ConversationReportView(page, controller) if controller.conversation is not None else None
        self.manual_sources = controller.manual_options()
        self.source = ft.Dropdown(label="Fuente del informe", value="inventory",
                                  options=[ft.DropdownOption(key=key, text=info[0])
                                           for key, info in self.manual_sources.items()],
                                  on_select=self._source_changed)
        self.state = ft.TextField(label="Estado o disponibilidad exactos", max_length=64)
        self.group = ft.Dropdown(label="Agrupar y contar por", value="")
        if self.manual_sources:
            self._configure_source()

    def _configure_source(self):
        _, columns, allows_state, date_label = self.manual_sources[self.source.value]
        self.start.label = f"{date_label} · desde"
        self.end.label = f"{date_label} · hasta"
        self.person.label = "Buscar nombre, equipo o área según la fuente"
        self.code.label = "Código exacto del registro o del activo"
        self.state.visible = allows_state
        self.state.value = ""
        self.group.options = [ft.DropdownOption(key="", text="Sin agrupación"),
                              *[ft.DropdownOption(key=key, text=label) for key, label in columns]]
        self.group.value = ""

    async def _source_changed(self, event):
        self.start.value = self.end.value = self.person.value = self.code.value = ""
        self._configure_source()
        await self._invalidate(event)

    def build(self):
        fields = (self.start,self.end,self.person,self.code)
        if self.manual_sources:
            fields = (self.source,*fields,self.state,self.group)
        for field in fields:
            field.col = {"xs":12,"md":6}
            if field is self.group:
                field.on_select = self._invalidate
            elif field is not self.source:
                field.on_change = self._invalidate
        manual = [
            ft.Text("Selecciona la fuente y los filtros del informe." if self.manual_sources else
                    "Préstamos vencidos pendientes de devolución",size=19,weight=ft.FontWeight.BOLD),
            ft.ResponsiveRow(list(fields),spacing=20,run_spacing=12),
            ft.Row([self.search,self.export],wrap=True,spacing=16),
            self.message,self.filters,self.summary,self.preview,
            ft.Row([self.previous,self.caption,self.next]),
        ]
        if self.chat is None:
            return ft.Column([ft.Text("Reportes",size=28,weight=ft.FontWeight.BOLD),
                              self.question,self.interpret,self.assistant_message,*manual],
                             expand=True,scroll=ft.ScrollMode.AUTO,spacing=16)
        # fix: conversación como entrada principal y reporte manual como alternativa.
        return ft.Column([
            self.chat.build(),
            ft.ExpansionTile(
                title=ft.Text("Reporte manual"),
                expanded_cross_axis_alignment=ft.CrossAxisAlignment.STRETCH,
                controls=[ft.Container(content=ft.Column(
                    manual, spacing=16, horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ), padding=16)],
            ),
        ], expand=True,scroll=ft.ScrollMode.AUTO,spacing=16,
           horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    async def _propose(self, event):
        if self.interpreting or self.busy:
            return
        self.interpreting = True
        self.question.disabled = self.interpret.disabled = True
        self.assistant_message.value = "Interpretando la solicitud en este equipo…"
        self.page.update()
        original_filters = self._filter_values()
        try:
            proposal = await asyncio.to_thread(self.controller.propose_filters, self.question.value or "")
            self.assistant_message.value = proposal.message
            if proposal.status == "ready":
                # fix: respetar una consulta o edición manual realizada durante la espera.
                if self.busy or self._filter_values() != original_filters:
                    self.assistant_message.value = "Los filtros manuales cambiaron. Vuelve a pedir la propuesta si la necesitas."
                    return
                self.start.value, self.end.value = proposal.start, proposal.end
                self.person.value, self.code.value = proposal.responsible, proposal.code
                await self._invalidate(None)
        except (ValueError, OllamaReportError) as error:
            self.assistant_message.value = str(error)
        finally:
            self.interpreting = False
            self.question.disabled = self.interpret.disabled = False
            self.page.update()

    def _filter_values(self):
        return tuple(field.value or "" for field in (self.start, self.end, self.person, self.code))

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
        self.message.value = "Preparando el informe…"
        self.page.update()
        try:
            filters = self._filter_values()
            if self.manual_sources:
                self.report = await asyncio.to_thread(self.controller.preview_manual, self.source.value, *filters,
                    self.state.value or "", self.group.value or "")
            else:
                self.report = await asyncio.to_thread(self.controller.preview_overdue_loans, *filters)
            self.index = 0
            self.message.value = ("Vista previa lista." if self.report.rows else
                                  self.report.empty_message)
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
        for field in (self.start,self.end,self.person,self.code,self.source,self.state,self.group):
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
        total_pages = (len(report.rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE
        self.caption.value = f"Página {self.index+1} de {total_pages}" if total_pages else ""
        self.previous.disabled = self.index == 0
        self.next.disabled = offset + self.PAGE_SIZE >= len(report.rows)
        self.preview.content = self._preview_table(report, offset) if report.rows else None

    def _preview_table(self, report, offset):
        # fix: el ancho proporcional del PDF no representa píxeles de pantalla.
        widths = []
        for index, column in enumerate(report.columns):
            longest = max((len(line) for row in report.rows for line in row[index].splitlines()), default=0)
            widths.append(min(360, max(120, 32 + 9 * max(len(column.label), longest))))
        flexible = max(range(len(widths)), key=widths.__getitem__)
        columns = [
            fdt.DataColumn2(label=ft.Text(column.label, no_wrap=True),
                            fixed_width=None if index == flexible else widths[index],
                            numeric=column.alignment == "RIGHT")
            for index, column in enumerate(report.columns)
        ]
        rows = []
        for row in report.rows[offset:offset+self.PAGE_SIZE]:
            lines = max(
                sum(max(1, len(wrap(line, max(1, (width-32)//9)))) for line in value.split("\n"))
                for width, value in zip(widths, row)
            )
            rows.append(fdt.DataRow2(
                cells=[ft.DataCell(ft.Text(value, tooltip=value, max_lines=5)) for value in row],
                specific_row_height=max(48, 18 + 22 * min(lines, 5)),
            ))
        return fdt.DataTable2(
            height=390, min_width=sum(widths)+32, horizontal_margin=14, column_spacing=20,
            fixed_top_rows=1, visible_horizontal_scroll_bar=True, visible_vertical_scroll_bar=True,
            columns=columns, rows=rows, heading_row_color="#4C2914",
            heading_text_style=ft.TextStyle(color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),
        )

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
                dialog_title="Guardar informe de EL CARRIEL",
                file_name=f"Informe_EL_CARRIEL_{report.generated:%Y-%m-%d}.pdf",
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
