import asyncio
import logging
from datetime import date
import flet as ft
from views.table_pager import TablePager


class NotificationView:
    def __init__(self,page,service):
        self.page,self.service=page,service
        self.items=[]
        self.message=ft.Text()
        self.list=ft.Column(spacing=14,scroll=ft.ScrollMode.AUTO,expand=True)
        self.pager=TablePager(self.render)

    def build(self):
        self.reload()
        return ft.Column([
            ft.Row([ft.Text('Notificaciones',size=28,weight=ft.FontWeight.BOLD),
                    ft.IconButton(ft.Icons.REFRESH,tooltip='Actualizar notificaciones',on_click=self.refresh)]),
            ft.Text('Préstamos vencidos pendientes de devolución. Al recibirlos dejan de aparecer aquí.'),
            self.message,self.list,self.pager.control],expand=True,spacing=18)

    def reload(self):
        try:
            self.items=self.service.pending()
            self.message.value=f'{len(self.items)} préstamo(s) vencido(s)' if self.items else 'No hay préstamos vencidos pendientes.'
            if self.service.delivery_issue:
                self.message.value += ' No se pudo emitir el aviso de Windows. Los pendientes siguen disponibles aquí.'
            self.render(update=False)
        except Exception:
            logging.exception('Error al consultar notificaciones')
            self.message.value='No se pudieron consultar los avisos. Pulsa Actualizar para reintentar.'

    def render(self,update=True):
        self.list.controls=[ft.Container(padding=18,border_radius=12,bgcolor='#FFF3D6',content=ft.Column([
            ft.Text(f'{n.code} · Préstamo vencido',weight=ft.FontWeight.BOLD),
            ft.Text(n.asset),ft.Text(f'Responsable: {n.responsible}'),
            ft.Text(f'Cantidad: {n.quantity} · Venció: {n.due} · Retraso: {(date.today()-date.fromisoformat(n.due)).days} día(s)'),
            ft.Text('Registra la devolución desde Préstamos y vuelve a esta ventana.')]))
            for n in self.pager.seleccionar(self.items)]
        if update:self.page.update()

    async def refresh(self,event):
        self.reload()
        self.page.update()
