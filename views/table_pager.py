import flet as ft


class TablePager:
    """Muestra hasta 25 filas por página para limitar el trabajo del cliente Flet."""

    def __init__(self, actualizar):
        self.numero = 0
        self.total = 0
        self.actualizar = actualizar
        self.anterior = ft.IconButton(icon=ft.Icons.CHEVRON_LEFT, tooltip="Página anterior", on_click=self._mover, data=-1)
        self.siguiente = ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT, tooltip="Página siguiente", on_click=self._mover, data=1)
        self.etiqueta = ft.Text()
        self.control = ft.Row([self.anterior, self.etiqueta, self.siguiente], spacing=4)

    def seleccionar(self, elementos):
        self.total = max(1, (len(elementos) + 24) // 25)
        self.numero = min(self.numero, self.total - 1)
        self.etiqueta.value = f"Página {self.numero + 1} de {self.total}"
        self.anterior.disabled = self.numero == 0
        self.siguiente.disabled = self.numero + 1 >= self.total
        self.control.visible = self.total > 1
        return elementos[self.numero * 25:(self.numero + 1) * 25]

    def _mover(self, event):
        self.numero = max(0, min(self.numero + event.control.data, self.total - 1))
        self.actualizar()
