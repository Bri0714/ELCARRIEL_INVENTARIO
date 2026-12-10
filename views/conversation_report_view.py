"""Conversación local de reportes para Flet."""
import asyncio
import logging

import flet as ft

from services.ollama_report_client import OllamaReportError


class ConversationReportView:
    EXAMPLES = ("¿Qué activos entraron esta semana?", "Muéstrame los préstamos vencidos pendientes.",
                "Genera un PDF de las bajas del mes pasado.", "¿Quién tiene asignado el activo TIC-PER-001?")

    def __init__(self, page, controller):
        self.page = page
        self.controller = controller
        self.previous = ""
        self.busy = False
        self.turns = ft.Column(spacing=14, scroll=ft.ScrollMode.AUTO, auto_scroll=True, height=420)
        self.question = ft.TextField(hint_text="Escribe qué quieres consultar o qué PDF necesitas",
                                     max_length=1000, expand=True, on_submit=self._send)
        self.send = ft.IconButton(ft.Icons.SEND, tooltip="Enviar solicitud", on_click=self._send)
        self.clear = ft.TextButton("Nueva conversación", icon=ft.Icons.CHAT, on_click=self._clear)
        self.status = ft.Text()
        self._welcome()

    def build(self):
        return ft.Column([
            ft.Row([ft.Text("Asistente de IA", size=26, weight=ft.FontWeight.BOLD), self.clear], wrap=True),
            ft.Container(content=self.turns, padding=18, border_radius=14, bgcolor="#F8F5EE"),
            self.status, ft.Row([self.question, self.send]),
        ], spacing=12)

    def _welcome(self):
        self.turns.controls = [ft.Text("Consulta inventario, entradas, bajas, asignaciones, préstamos y devoluciones."),
            ft.Row([ft.OutlinedButton(text, data=text, on_click=self._example) for text in self.EXAMPLES], wrap=True)]

    async def _clear(self, event):
        if not self.busy:
            self.previous = ""
            self.question.value = self.status.value = ""
            self._welcome()
            self.page.update()

    async def _example(self, event):
        if not self.busy:
            self.question.value = event.control.data
            await self._send(event)

    def _add(self, text, own=False, report=None):
        controls = [ft.Text(text, selectable=True)]
        if report:
            controls.append(ft.Text(" · ".join(report.filters), size=12))
            controls.append(ft.Text(" · ".join(f"{key}: {value}" for key, value in report.metrics), weight=ft.FontWeight.BOLD))
            if report.rows:
                headers = " · ".join(column.label for column in report.columns)
                preview = [ft.Text(headers, size=12, weight=ft.FontWeight.BOLD)]
                preview += [ft.Text(" · ".join(row), size=12, selectable=True) for row in report.rows[:3]]
                if len(report.rows) > 3:
                    preview.append(ft.Text(f"Vista previa de 3 de {len(report.rows)} filas. El PDF contiene el informe completo.", size=12))
                controls.extend(preview)
            controls.append(ft.TextButton("Guardar PDF", icon=ft.Icons.PICTURE_AS_PDF, data=report, on_click=self._save))
        self.turns.controls.append(ft.Row([ft.Container(
            width=min(700, max(190, (self.page.width or 1050)-350)), padding=14, border_radius=12,
            bgcolor="#E7EFDB" if own else "#FFFFFF",
            content=ft.Column(controls, spacing=8),
        )], alignment=ft.MainAxisAlignment.END if own else ft.MainAxisAlignment.START))
        if len(self.turns.controls) > 22:
            self.turns.controls = self.turns.controls[-22:]

    async def _send(self, event):
        if self.busy:
            return
        question = (self.question.value or "").strip()
        if not question:
            return
        self.question.value = ""
        self.busy = self.send.disabled = self.clear.disabled = True
        self._add(question, own=True)
        self.status.value = "Consultando en este equipo…"
        self.page.update()
        try:
            reply = await asyncio.to_thread(self.controller.ask, question, self.previous)
            self.previous = question
            self._add(reply.message, report=reply.report)
        except (ValueError, OllamaReportError) as error:
            self._add(str(error))
        except Exception:
            logging.exception("Error al preparar la consulta conversacional")
            self._add("No pude preparar el reporte. Puedes volver a intentar o usar el reporte manual.")
        finally:
            self.busy = self.send.disabled = self.clear.disabled = False
            self.status.value = ""
            self.page.update()

    async def _save(self, event):
        if self.busy:
            return
        self.busy = self.send.disabled = self.clear.disabled = True
        event.control.disabled = True
        self.status.value = "Preparando el PDF…"
        self.page.update()
        try:
            report = event.control.data
            data = await asyncio.to_thread(self.controller.export_pdf, report)
            path = await ft.FilePicker().save_file(
                dialog_title="Guardar reporte de EL CARRIEL",
                file_name=f"Reporte_EL_CARRIEL_{report.generated:%Y-%m-%d}.pdf",
                file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["pdf"], src_bytes=data)
            self.status.value = "PDF guardado." if path else "Exportación cancelada."
        except Exception:
            logging.exception("Error al guardar el PDF del asistente")
            self.status.value = "No pude guardar el PDF. Revisa la carpeta e inténtalo de nuevo."
        finally:
            event.control.disabled = False
            self.busy = self.send.disabled = self.clear.disabled = False
            self.page.update()
