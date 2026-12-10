"""
Vista principal de navegación de la aplicación.

El Shell contiene el menú lateral y controla
qué vista se muestra en el área principal.
"""

import asyncio  # fix: actualizar campana sin bloquear la navegación.
import logging
import flet as ft
from services.notification_service import NotificationService  # fix: integrar módulo nuevo.
from services.windows_notifier import WindowsNotifier
from views.notification_view import NotificationView

from controllers.asset_controller import AssetController
from views.asset_form_view import AssetFormView
from views.asset_list_view import AssetListView
from controllers.assignment_controller import AssignmentController
from views.assignment_view import AssignmentView
from views.loan_view import LoanView  # fix: vista de préstamos.
from views.history_view import HistoryView  # fix: acceso a la consulta de auditoría.


class InventoryShell:
    """
    Contenedor principal de navegación
    de la aplicación.
    """

    def __init__(
        self,
        page: ft.Page,
        controller: AssetController,
        assignment_controller: AssignmentController,
        loan_controller,
        history_controller,
        report_view=None,
    ) -> None:

        self.notification_service = NotificationService(loan_controller, notifier=WindowsNotifier())
        self.notification_view = NotificationView(page,self.notification_service)
        self.page = page
        self.report_view = report_view
        self.controller = controller
        self.assignment_view = AssignmentView(page, assignment_controller)
        self.loan_view = LoanView(page, loan_controller)  # fix: conectar módulo de préstamos.
        self.history_view = HistoryView(page, history_controller)  # fix: consultar solo al entrar al módulo.

        # ====================================================
        # VISTAS
        # ====================================================

        self.asset_form_view = AssetFormView(
            page=self.page,
            controller=self.controller,
        )

        self.asset_list_view = AssetListView(
            page=self.page,
            controller=self.controller,
        )

        # ====================================================
        # CONTENIDO PRINCIPAL
        # ====================================================

        self.contenido = ft.Container(
            expand=True,
            padding=30,
        )

        # ====================================================
        # MENÚ LATERAL
        # ====================================================

        # fix: badges independientes para iconos seleccionado y normal.
        self._notification_badges = [ft.Badge(label="0", label_visible=False,
            bgcolor="#B3261E", text_color=ft.Colors.WHITE) for _ in range(2)]
        self._notification_count = object()
        self._counter_task = None
        # fix: plegar el menú sin desmontar la vista activa.
        self._logo = ft.Image(src="carriel.png", width=180, height=150, fit=ft.BoxFit.CONTAIN)
        self._menu_toggle = ft.IconButton(
            icon=ft.Icons.CHEVRON_LEFT,
            icon_color="#4C2914",
            tooltip="Plegar menú",
            on_click=self._alternar_menu,
        )
        self.menu = ft.NavigationRail(
            selected_index=0,

            extended=True,
            scrollable=True,  # fix: mantener accesibles las opciones en ventanas bajas.

            min_width=80,

            min_extended_width=220,


            label_type=(
                ft.NavigationRailLabelType.NONE
            ),

            bgcolor="#F0D381",

            indicator_color="#5F981E",

            leading=ft.Column(
                controls=[ft.Container(content=self._logo, padding=20), self._menu_toggle],
                spacing=0,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),

            destinations=[

                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.ADD_BOX_OUTLINED, color=ft.Colors.WHITE),
                    selected_icon=ft.Icon(ft.Icons.ADD_BOX, color=ft.Colors.WHITE),
                    label="Registrar activo",
                ),

                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.INVENTORY_2_OUTLINED, color=ft.Colors.WHITE),
                    selected_icon=ft.Icon(ft.Icons.INVENTORY_2, color=ft.Colors.WHITE),
                    label="Inventario",
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.ASSIGNMENT_OUTLINED, color=ft.Colors.WHITE),
                    selected_icon=ft.Icon(ft.Icons.ASSIGNMENT, color=ft.Colors.WHITE),
                    label="Asignaciones",
                ),
                # fix: acceso al módulo de préstamos temporales.
                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.SCHEDULE_OUTLINED, color=ft.Colors.WHITE),
                    selected_icon=ft.Icon(ft.Icons.SCHEDULE, color=ft.Colors.WHITE),
                    label="Préstamos",
                ),
                # fix: acceso independiente a los préstamos vencidos.
                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.NOTIFICATIONS_OUTLINED,color=ft.Colors.WHITE, badge=self._notification_badges[0]),  # fix: total sin entrar a la bandeja.
                    selected_icon=ft.Icon(ft.Icons.NOTIFICATIONS,color=ft.Colors.WHITE, badge=self._notification_badges[1]),
                    label="Notificaciones"),
                # fix: añadir Historial sin cambiar los índices de los módulos existentes.
                ft.NavigationRailDestination(
                    icon=ft.Icon(ft.Icons.HISTORY, color=ft.Colors.WHITE),
                    selected_icon=ft.Icon(ft.Icons.HISTORY, color=ft.Colors.WHITE),
                    label="Historial"),
            ],

            on_change=self._cambiar_vista,
        )
        if self.report_view is not None:  # fix: identificar el Asistente de IA con un icono de conversación.
            self.menu.destinations.append(ft.NavigationRailDestination(
                icon=ft.Icon(ft.Icons.CHAT_BUBBLE_OUTLINE, color=ft.Colors.WHITE),
                selected_icon=ft.Icon(ft.Icons.CHAT_BUBBLE, color=ft.Colors.WHITE),
                label="Asistente de IA",
            ))
        for destination in self.menu.destinations:
            destination.icon.tooltip = destination.label
            destination.selected_icon.tooltip = destination.label

    async def _alternar_menu(self, event):
        expanded = not self.menu.extended
        self.menu.extended = expanded
        self._logo.visible = expanded
        self.menu.leading.controls[0].visible = expanded
        self._menu_toggle.icon = ft.Icons.CHEVRON_LEFT if expanded else ft.Icons.CHEVRON_RIGHT
        self._menu_toggle.tooltip = "Plegar menú" if expanded else "Expandir menú"
        self.page.update()

    def _set_notification_count(self, count):
        # fix: enviar cambios gráficos únicamente si varía el total.
        if self._notification_count == count:
            return False
        self._notification_count = count
        for badge in self._notification_badges:
            badge.label = "?" if count is None else ("99+" if count > 99 else str(count))
            badge.label_visible = count is None or count > 0
        self.menu.destinations[4].label = (
            "Notificaciones (?)" if count is None else f"Notificaciones ({count})")
        return True

    async def _watch_notification_count(self):
        # fix: una consulta pequeña cada cinco segundos, fuera del hilo de interfaz.
        while True:
            await asyncio.sleep(5)
            try:
                count = await asyncio.to_thread(self.notification_service.repository.count_pending)
            except Exception:
                logging.exception("No se pudo consultar el contador de notificaciones")
                count = None
            if self._set_notification_count(count):
                self.page.update()

    # ========================================================
    # CAMBIO DE VISTA
    # ========================================================

    def _cambiar_vista(
        self,
        event,
    ) -> None:

        # fix: conservar las vistas montadas; navegar no reconstruye formularios/tablas.
        indice = event.control.selected_index
        if indice not in range(len(self.menu.destinations)) or indice == self._indice_visible:
            return
        vistas = (self.asset_form_view, self.asset_list_view,
                  self.assignment_view, self.loan_view, self.notification_view, self.history_view,
                  self.report_view)  # fix: conservar la vista previa al navegar.
        if indice not in self._vistas:
            self._vistas[indice] = vistas[indice].build()
            self._panel.controls.append(self._vistas[indice])
        else:
            # fix: refrescar datos al volver para reflejar registros y vencimientos.
            recargar = (None, self.asset_list_view._cargar_activos,
                        self.assignment_view._recargar, self.loan_view.reload, self.notification_view.reload,
                        self.history_view.reload, None)[indice]  # fix: conservar el corte del reporte.
            if recargar:
                recargar()
        self._vistas[self._indice_visible].visible = False
        self._vistas[indice].visible = True
        self._indice_visible = indice
        self.page.update()

    # ========================================================
    # CONSTRUIR SHELL
    # ========================================================

    def build(
        self,
    ) -> ft.Control:

        # La aplicación inicia mostrando
        # el formulario de registro.
        # fix: crear cada raíz una sola vez y alternar visibilidad sin desmontarla.
        # fix: mostrar el total desde el inicio; conservar una sola tarea por Shell.
        try:
            count = self.notification_service.repository.count_pending()
        except Exception:
            logging.exception("No se pudo iniciar el contador de notificaciones")
            count = None
        self._set_notification_count(count)
        if self._counter_task is None:
            self._counter_task = self.page.run_task(self._watch_notification_count)
        self._indice_visible = 0
        self._vistas = {0: self.asset_form_view.build()}
        self._panel = ft.Column(controls=[self._vistas[0]], expand=True, spacing=0)
        self.contenido.content = self._panel

        return ft.Row(
            controls=[

                self.menu,

                ft.VerticalDivider(
                    width=1,
                ),

                self.contenido,
            ],

            expand=True,
            spacing=0,
        )
