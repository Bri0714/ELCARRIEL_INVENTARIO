"""
Vista para registrar activos.

Esta clase contiene únicamente la interfaz gráfica
del caso de uso "Registrar activo".
"""
import asyncio  # fix: caducidad del aviso de registro sin bloquear la interfaz.
import logging  # fix: registrar errores técnicos fuera del formulario.
import sqlite3
from threading import Lock
import flet as ft
from controllers.asset_controller import AssetController
from history_errors import HistoryError
from services.asset_request_service import AssetRequest

class AssetFormView:
    """
    Formulario para registrar un nuevo activo
    dentro del inventario.
    """

    def __init__(
        self,
        page: ft.Page,
        controller: AssetController,
    ) -> None:

        self.page = page
        self._history_request = AssetRequest()  # fix: conservar el intento ante fallos de guardado.
        self.controller = controller
        self._guardado = Lock()  # fix: un solo envío en curso por formulario.

        # ====================================================
        # CAMPOS DEL FORMULARIO
        # ====================================================

        self.categoria = ft.Dropdown(
            label="Categoría",
            options=[
                ft.DropdownOption(
                    key=categoria,
                    text=categoria,
                )
                for categoria
                in self.controller.categorias()
            ],
            width=240,
        )

        self.descripcion = ft.TextField(
            label="Elemento o descripción",
            width=240,
        )

        self.marca = ft.TextField(
            label="Marca",
            width=240,
        )

        self.modelo = ft.TextField(
            label="Modelo",
            width=240,
        )

        self.serial = ft.TextField(
            label="Serial",
            width=240,
        )

        self.cantidad = ft.TextField(
            label="Cantidad",
            value="1",
            keyboard_type=ft.KeyboardType.NUMBER,
            width=240,
        )

        self.unidad = ft.Dropdown(
            label="Unidad",
            value="Unidad",
            options=[
                ft.DropdownOption(
                    key=unidad,
                    text=unidad,
                )
                for unidad
                in self.controller.unidades()
            ],
            width=240,
        )

        self.estado = ft.Dropdown(
            label="Estado",
            value="Operativo",
            options=[
                ft.DropdownOption(
                    key=estado,
                    text=estado,
                )
                for estado
                in self.controller.estados()
            ],
            width=240,
        )

        self.disponibilidad = ft.Dropdown(
            label="Disponibilidad",
            value="Disponible",
            options=[
                ft.DropdownOption(
                    key=disponibilidad,
                    text=disponibilidad,
                )
                for disponibilidad
                in self.controller.disponibilidades()
            ],
            width=240,
        )

        self.ubicacion = ft.TextField(
            label="Área o ubicación",
            width=240,
        )

        self.responsable = ft.TextField(
            label="Responsable",
            width=240,
        )

        self.observaciones = ft.TextField(
            label="Observaciones",
            multiline=True,
            min_lines=3,
            max_lines=5,
            width=240,
        )


        # ====================================================
        # MENSAJE DE RESULTADO
        # ====================================================

        self.mensaje = ft.Text()
        self._mensaje_version = 0  # fix: un temporizador anterior no borra mensajes nuevos.


        # ====================================================
        # BOTÓN
        # ====================================================

        self.boton_guardar = ft.FilledButton(
            content="Guardar activo",
            icon=ft.Icons.SAVE,
            bgcolor="#5F981E",
            color=ft.Colors.WHITE,
            on_click=self._guardar,
        )


    # ========================================================
    # CONSTRUIR LA VISTA
    # ========================================================

    def build(self) -> ft.Control:
        """
        Construye y devuelve el formulario completo.
        """

        return ft.Column(
            controls=[
            
                ft.Text(
                    "Registrar activo",
                    size=28,
                    weight=ft.FontWeight.BOLD,
                ),

                ft.Text(
                    "Ingrese la información del elemento "
                    "que desea agregar al inventario."
                ),

                ft.Divider(),

                ft.Row(
                    controls=[
                        self.categoria,
                        self.descripcion,
                        self.marca,
                        self.modelo,
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    wrap=True,
                    spacing=20,
                    run_spacing=20,
                ),

                ft.Row(
                    controls=[
                        self.cantidad,
                        self.unidad,
                        self.estado,
                        self.disponibilidad,
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    wrap=True,
                    spacing=20,
                    run_spacing=20
                ),

                ft.Row(
                    controls=[
                        self.ubicacion,
                        self.responsable,
                        self.serial,
                        self.observaciones,
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    wrap=True,
                    spacing=20,
                    run_spacing=20,
                ),

                ft.Divider(),

                self.boton_guardar,

                self.mensaje,
            ],

            expand=True,  # fix: ocupar el alto disponible para centrar y limitar el scroll del formulario.
            spacing=30,
            scroll=ft.ScrollMode.AUTO,
            alignment=ft.MainAxisAlignment.CENTER,  
            horizontal_alignment=ft.CrossAxisAlignment.CENTER
        )  

    # ========================================================
    # EVENTO PARA MOSTRAR EL MENSAJE Y OCULTARLO
    # ========================================================

    def _mostrar_mensaje(self, texto: str, color: str, temporal: bool = False) -> None:
        # fix: conservar errores para corregirlos y caducar solo el aviso de éxito.
        self._mensaje_version += 1
        self.mensaje.value = texto
        self.mensaje.color = color
        if temporal:
            self.page.run_task(self._ocultar_mensaje, self._mensaje_version)

    async def _ocultar_mensaje(self, version: int) -> None:
        # fix: también caduca cuando el formulario está oculto al cambiar de módulo.
        await asyncio.sleep(6)
        if version == self._mensaje_version:
            self.mensaje.value = ""
            self.page.update()

    def _guardar(self, event) -> None:
        if not self._guardado.acquire(blocking=False):  # fix: ignorar clics simultáneos.
            return
        try:
            self.boton_guardar.disabled = True
            self.page.update()
            self._registrar()
        finally:
            self.boton_guardar.disabled = False  # fix: permitir corregir y reintentar.
            try:
                self.page.update()
            finally:
                self._guardado.release()

    def _registrar(self) -> None:
        try:
            payload = dict(
                categoria=self.categoria.value or "",
                descripcion=self.descripcion.value or "",
                marca=self.marca.value or "",
                modelo=self.modelo.value or "",
                serial=self.serial.value or "",
                cantidad=self.cantidad.value or "",
                unidad=self.unidad.value or "",
                estado=self.estado.value or "",
                disponibilidad=(
                    self.disponibilidad.value or ""
                ),
                ubicacion=self.ubicacion.value or "",
                responsable=(
                    self.responsable.value or ""
                ),
                observaciones=(
                    self.observaciones.value or ""
                ),
            )

            # fix: reintentos iguales reutilizan el token; cambiar campos crea uno nuevo.
            asset = self.controller.registrar(**payload, operation_id=self._history_request.identify(payload))

        except HistoryError as error:
            logging.exception('No se pudo registrar el activo y su historial')
            self._mostrar_mensaje(str(error), ft.Colors.RED)
        except ValueError as error:  # fix: conservar los campos y mostrar la validación.
            self._mostrar_mensaje(str(error), ft.Colors.RED)
        except sqlite3.OperationalError as error:  # fix: distinguir una base ocupada.
            logging.exception("Error de acceso al registrar un activo")
            codigo = getattr(error, "sqlite_errorcode", 0) or 0
            if (codigo & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                mensaje = "El inventario está ocupado. Espera unos segundos y vuelve a guardar."
            else:
                mensaje = "No se pudo guardar. Revisa el acceso a la base de datos."
            self._mostrar_mensaje(mensaje, ft.Colors.RED)
        except Exception:  # fix: el detalle técnico queda en el log.
            logging.exception("Error inesperado al registrar un activo")
            self._mostrar_mensaje("No se pudo registrar el activo. Contacta a Sistemas.", ft.Colors.RED)
        else:  # fix: limpiar únicamente después de confirmar el registro.
            self._limpiar_formulario()
            self._history_request.clear()  # fix: el siguiente registro es una operación nueva.
            self._mostrar_mensaje(f"Activo registrado correctamente. Código generado: {asset.codigo}", ft.Colors.GREEN, temporal=True)

    # ========================================================
    # LIMPIAR FORMULARIO
    # ========================================================

    def _limpiar_formulario(
        self,
    ) -> None:
        """
        Limpia los campos después de registrar
        correctamente un activo.
        """

        self.categoria.value = None

        self.descripcion.value = ""

        self.marca.value = ""

        self.modelo.value = ""

        self.serial.value = ""

        self.cantidad.value = "1"

        self.unidad.value = "Unidad"

        self.estado.value = "Operativo"

        self.disponibilidad.value = "Disponible"

        self.ubicacion.value = ""

        self.responsable.value = ""

        self.observaciones.value = ""
