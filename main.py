"""
Punto de entrada principal de la aplicación.

Ensambla todos mis elementos
"""

from pathlib import Path  # fix: localizar el icono del proyecto.
import logging  # fix: conservar el diagnóstico de inicio.
import sqlite3  # fix: identificar fallos de almacenamiento.

import flet as ft

from controllers.asset_controller import AssetController
from database import initialize_database, DATABASE_PATH
from controllers.history_controller import HistoryController
from controllers.report_controller import ReportController
from services.ollama_report_client import OllamaReportClient
from repositories.conversation_report_repository import SQLiteConversationReportRepository
from services.conversation_report_service import ConversationReportService
from repositories.sqlite_report_repository import SQLiteReportRepository
from services.report_service import OverdueLoanReport
from views.report_view import ReportView
from services.history_browse_service import HistoryBrowseService
from history_errors import HistoryError
from services.asset_history_service import initialize_asset_history
from services.operation_history_service import initialize_operation_history
from repositories.sqlite_asset_repository import SQLiteAssetRepository
# from views.asset_form_view import AssetFormView
# from views.asset_list_view import AssetListView
from views.shell import InventoryShell
from controllers.assignment_controller import AssignmentController
from repositories.sqlite_assignment_repository import SqliteAssignmentRepository
from controllers.loan_controller import LoanController  # fix: conectar los casos de uso de préstamos.
from repositories.sqlite_loan_repository import SqliteLoanRepository  # fix: persistir préstamos en SQLite.


def main(
    page: ft.Page,
) -> None:
    """
    Inicializa la aplicación y muestra
    el formulario de registro de activos.
    """

    # ========================================================
    # CONFIGURACIÓN GENERAL DE LA VENTANA
    # ========================================================

    page.title = "EL CARRIEL"  # fix: mantener el nombre de la empresa en todas las vistas.
    page.window.icon = str(Path(__file__).resolve().parent / "assets" / "carriel.ico")  # fix: icono de Windows.

    page.padding = 0

    page.theme_mode = ft.ThemeMode.LIGHT

    # fix: usar Poppins local en textos, formularios, tablas y dialogos.
    page.fonts = {"Poppins": "fonts/Poppins-Regular.ttf"}
    page.theme = ft.Theme(font_family="Poppins")


    # ========================================================
    # INICIALIZAR BASE DE DATOS
    # ========================================================

    # Crea la base de datos y la tabla assets
    # si todavía no existen.
    try:  # fix: impedir el registro si falla la preparación de la base.
        initialize_database()
        initialize_asset_history()  # fix: preparar auditoría antes de habilitar escrituras.
        initialize_operation_history()  # fix: foto inicial de asignaciones y préstamos sin inventar movimientos.
    except (OSError, sqlite3.Error, HistoryError):
        logging.exception('Error al preparar el inventario')
        page.add(ft.Text('No se pudo abrir el inventario. Revisa el acceso a la base de datos.'))
        return


    # ========================================================
    # CREAR REPOSITORIO
    # ========================================================

    # Por ahora utilizamos SQLite.
    repository = SQLiteAssetRepository()


    # ========================================================
    # CREAR CONTROLADOR
    # ========================================================

    # El Controller recibe el repositorio.
    controller = AssetController(
        repository
    )


    # ========================================================
    # CREAR VISTA
    # ========================================================

    shell = InventoryShell(
        page=page,
        controller=controller,
        assignment_controller=AssignmentController(SqliteAssignmentRepository(), repository),
        loan_controller=LoanController(SqliteLoanRepository(), repository),  # fix: inyectar dependencias de préstamos.
        history_controller=HistoryController(HistoryBrowseService(DATABASE_PATH)),  # fix: consulta independiente de solo lectura.
        report_view=ReportView(page, ReportController(  # fix: ensamblar las capas de Reportes.
            OverdueLoanReport(SQLiteReportRepository(DATABASE_PATH)),
            Path(__file__).resolve().parent / "assets" / "carriel.png",
            conversation=ConversationReportService(OllamaReportClient(), SQLiteConversationReportRepository(DATABASE_PATH)),
        )),
    )


    # ========================================================
    # MOSTRAR VISTA
    # ========================================================
    page.add(
        shell.build()
    )
    # fix: emitir avisos al inicio sin bloquear la interfaz ni impedir su apertura.
    async def notify_startup():
        import asyncio
        try:
            await asyncio.to_thread(shell.notification_service.startup)
        except Exception:
            logging.exception('No se pudieron revisar las notificaciones al iniciar')
    page.run_task(notify_startup)

# ============================================================
# INICIAR FLET
# ============================================================

ft.run(main, assets_dir=str(Path(__file__).resolve().parent / "assets"))  # fix: resolver logo y fuente desde el proyecto.
