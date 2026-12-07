"""Vista de auditoría: consulta paginada y comparación, sin acciones de escritura."""

import asyncio
from dataclasses import replace
from datetime import datetime
import logging
from textwrap import wrap

import flet as ft
import flet_datatable2 as fdt

from controllers.history_controller import COLOMBIA
from history_errors import HistoryError


MODULE_LABELS = {'inventario': 'Inventario', 'asignaciones': 'Asignaciones', 'prestamos': 'Préstamos'}
EVENT_LABELS = {
    'asset.created': 'Activo registrado', 'asset.edited': 'Activo editado',
    'asset.retired_partial': 'Baja parcial', 'asset.retired_total': 'Baja total',
    'asset.updated_by_assignment': 'Activo actualizado por asignación',
    'asset.updated_by_loan': 'Activo actualizado por préstamo',
    'assignment.created': 'Asignación registrada', 'assignment.returned': 'Asignación devuelta',
    'assignment.cancelled': 'Asignación cancelada', 'assignment.closed_by_retirement': 'Asignación cerrada por baja',
    'loan.created': 'Préstamo registrado', 'loan.edited': 'Préstamo editado',
    'loan.overdue': 'Préstamo vencido', 'loan.returned': 'Préstamo devuelto',
    'entity.initial_snapshot': 'Estado inicial',
}
FIELD_LABELS = {
    'codigo':'Código', 'categoria':'Categoría', 'descripcion':'Descripción', 'marca':'Marca',
    'modelo':'Modelo', 'serial':'Serial', 'cantidad':'Cantidad', 'unidad':'Unidad', 'estado':'Estado',
    'disponibilidad':'Disponibilidad', 'ubicacion':'Área / ubicación', 'responsable':'Responsable',
    'observaciones':'Observaciones', 'fecha_registro':'Fecha de registro', 'causa_baja':'Causa de baja',
    'detalle_baja':'Detalle de baja', 'fecha_baja':'Fecha de baja', 'motivo_edicion':'Motivo de edición',
    'disponibilidad_previa':'Disponibilidad anterior a la reserva', 'fecha_asignacion':'Fecha de asignación',
    'fecha_cierre':'Fecha de cierre', 'persona_entrega':'Persona que entrega',
    'estado_equipo_salida':'Estado físico al entregar', 'fecha_prestamo':'Fecha del préstamo',
    'fecha_vencimiento':'Fecha prevista de devolución', 'fecha_devolucion':'Fecha de devolución',
    'estado_equipo_retorno':'Estado físico al recibir',
}


def local_time(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(COLOMBIA).strftime('%Y-%m-%d %H:%M:%S')


def display(value):
    return 'Sin dato' if value is None or value == '' else str(value)


def snapshot_fields(event, include_unchanged=False):
    before, after = event['before'], event['after']
    result = []
    if 'asset_id' in after and (before is None or include_unchanged or before.get('asset_id') != after['asset_id']):
        previous = ('Sin registro anterior' if before is None else
            f"{event.get('previous_asset_code','')} · {event.get('previous_asset_description','')}")
        result.append(('Activo relacionado', previous, f"{event['asset_code']} · {event['asset_description']}"))
    for key, label in FIELD_LABELS.items():
        if key not in after and (before is None or key not in before):
            continue
        previous = before.get(key) if before is not None else None
        current = after.get(key)
        if before is None or include_unchanged or previous != current:
            result.append((label, 'Sin registro anterior' if before is None else display(previous), display(current)))
    return result


class HistoryView:
    def __init__(self, page, controller):
        self.page, self.controller = page, controller
        self.items = ()
        self._generation = 0
        self._detail_generation = 0
        self._loading = False
        self._filters = None
        self._cursors = [None]
        self._next_cursor = None
        self._relation = {}
        self.module = ft.Dropdown(label='Módulo', value='', options=[ft.DropdownOption(key='', text='Todos')]+
            [ft.DropdownOption(key=k, text=v) for k,v in MODULE_LABELS.items()])
        self.action = ft.Dropdown(label='Acción', value='', options=[ft.DropdownOption(key='', text='Todas')]+
            [ft.DropdownOption(key=k, text=v) for k,v in EVENT_LABELS.items()])
        self.code = ft.TextField(label='Código exacto de activo, asignación o préstamo', prefix_icon=ft.Icons.SEARCH,
            hint_text='Ej.: TIC-PER-001 o PRE-000001', on_submit=self._apply)
        self.actor = ft.TextField(label='Usuario Windows exacto (opcional)', hint_text='EQUIPO\\usuario',
            prefix_icon=ft.Icons.PERSON, on_submit=self._apply)
        self.start = ft.TextField(label='Registrado desde', hint_text='AAAA-MM-DD', on_submit=self._apply)
        self.end = ft.TextField(label='Registrado hasta (inclusive)', hint_text='AAAA-MM-DD', on_submit=self._apply)
        self.apply = ft.FilledButton('Buscar', icon=ft.Icons.SEARCH, on_click=self._apply)
        self.clear = ft.TextButton('Limpiar filtros', icon=ft.Icons.FILTER_ALT_OFF, on_click=self._clear)
        self.refresh = ft.IconButton(icon=ft.Icons.REFRESH, tooltip='Actualizar historial', on_click=self._apply)
        self.message = ft.Text()
        self.context = ft.Text(visible=False)
        self.progress = ft.ProgressBar(visible=False)
        self.previous = ft.IconButton(icon=ft.Icons.CHEVRON_LEFT, tooltip='Página anterior', on_click=self._previous)
        self.next = ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT, tooltip='Página siguiente', on_click=self._next)
        self.page_label = ft.Text('Página 1')
        headings = (('Registrado (Colombia)',190),('Módulo',145),('Acción',275),('Registro',155),
                    ('Activo relacionado',300),('Realizado por',240),('Fecha efectiva',145),('Detalle',100))
        self.table = fdt.DataTable2(height=390, min_width=sum(w for _,w in headings),
            fixed_top_rows=1, fixed_left_columns=1, column_spacing=20, horizontal_margin=14,
            visible_horizontal_scroll_bar=True, visible_vertical_scroll_bar=True,
            heading_row_color=ft.Colors.with_opacity(0.8,'#4C2914'),
            heading_text_style=ft.TextStyle(color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),
            columns=[fdt.DataColumn2(label=ft.Text(label), fixed_width=width) for label,width in headings],
            empty=ft.Text('Sin eventos para mostrar.'))
        self._busy(False)

    def build(self):
        for control in (self.module,self.action,self.code,self.actor,self.start,self.end):
            control.col={'xs':12,'md':6,'xl':4}
        root = ft.Column([
            ft.Text('Historial',size=28,weight=ft.FontWeight.BOLD),
            ft.Text('Consulta los cambios de Inventario, Asignaciones y Préstamos. Las fechas de registro se muestran en hora de Colombia.'),
            ft.ResponsiveRow([self.module,self.action,self.code,self.actor,self.start,self.end], spacing=20,run_spacing=18),
            ft.Row([self.apply,self.clear,self.refresh],wrap=True,spacing=12), self.context,self.progress,self.message,
            self.table,ft.Row([self.previous,self.page_label,self.next],spacing=4),
        ],spacing=18,scroll=ft.ScrollMode.AUTO,expand=True,horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.reload()
        return root

    def _busy(self, value):
        self._loading = value
        self.progress.visible=value
        self.apply.disabled=self.refresh.disabled=value
        self.previous.disabled=value or len(self._cursors)==1
        self.next.disabled=value or self._next_cursor is None

    def reload(self):
        self._generation += 1
        self._detail_generation += 1
        try:
            filters = self.controller.filters(module=self.module.value,event_type=self.action.value,
                code=self.code.value,actor=self.actor.value,start=self.start.value,end=self.end.value,**self._relation)
        except HistoryError as error:
            self.items=(); self.table.rows=[]; self._next_cursor=None; self._cursors=[None]
            self.message.value=str(error); self.page_label.value='Página 1'; self._busy(False)
            self.page.update()
            return
        self._request(filters,[None])

    def _request(self, filters, cursors):
        self._generation += 1
        generation=self._generation
        self._busy(True)
        self.message.value='Consultando historial…'
        self.page.update()
        self.page.run_task(self._load,generation,filters,cursors)

    async def _load(self, generation, filters, cursors):
        try:
            result=await asyncio.to_thread(self.controller.list_events,replace(filters,before_event_id=cursors[-1]))
            if generation != self._generation:
                return
            self._filters=filters; self._cursors=cursors; self._next_cursor=result.next_before_id
            self.items=result.items
            self._render()
            self.page_label.value=f'Página {len(cursors)} · {len(self.items)} evento(s)'
            self.message.value='Eventos ordenados del más reciente al más antiguo.' if self.items else 'No hay eventos que coincidan con los filtros.'
        except Exception as error:
            if generation != self._generation:
                return
            logging.exception('No se pudo consultar Historial')
            self.items=(); self.table.rows=[]; self._next_cursor=None
            self._filters=filters; self._cursors=[None]; self.page_label.value='Página 1'
            self.message.value=str(error) if isinstance(error,HistoryError) else 'No se pudo consultar el Historial. Pulsa Actualizar para reintentar.'
        finally:
            if generation==self._generation:
                self._busy(False)
                self.page.update()

    def _render(self):
        rows=[]
        for event in self.items:
            asset = f"{event['asset_code']} · {event['asset_description']}" if event['asset_code'] else 'Referencia no disponible'
            values=(local_time(event['recorded_at_utc']),MODULE_LABELS[event['module']],EVENT_LABELS[event['event_type']],
                event['entity_code_snapshot'],asset,event['actor_label'],event['effective_on'] or 'No aplica')
            cells=[ft.DataCell(ft.Text(str(value),no_wrap=False,tooltip=str(value))) for value in values]
            lines=max(sum(max(1,len(wrap(part,max(1,int((column.fixed_width-28)/10)))))
                          for part in str(value).split('\n')) for value,column in zip(values,self.table.columns))
            cells.append(ft.DataCell(ft.IconButton(icon=ft.Icons.VISIBILITY,tooltip='Ver detalle del evento',
                data=event['event_id'],on_click=self._open_detail)))
            rows.append(fdt.DataRow2(cells=cells,specific_row_height=max(60,18+24*lines)))
        self.table.rows=rows

    def _apply(self,event):
        self.reload()

    def _clear(self,event):
        self.module.value=self.action.value=''
        self.code.value=self.actor.value=self.start.value=self.end.value=''
        self._relation={}; self.context.visible=False; self.context.value=''
        self.reload()

    def _next(self,event):
        if not self._loading and self._next_cursor is not None:
            self._request(self._filters,self._cursors+[self._next_cursor])

    def _previous(self,event):
        if not self._loading and len(self._cursors)>1:
            self._request(self._filters,self._cursors[:-1])

    def _open_detail(self,event):
        self._detail_generation+=1
        self.page.run_task(self._load_detail,self._detail_generation,event.control.data)

    async def _load_detail(self,generation,event_id):
        try:
            event=await asyncio.to_thread(self.controller.get_event,event_id)
            if generation==self._detail_generation:
                self._detail(event)
        except Exception as error:
            if generation==self._detail_generation:
                logging.exception('No se pudo abrir el detalle de Historial')
                self.message.value=str(error) if isinstance(error,HistoryError) else 'No se pudo abrir el detalle. Actualiza y vuelve a intentar.'
                self.page.update()

    def _related(self,event,operation=False):
        self.page.pop_dialog()
        self.module.value=self.action.value=''
        self.code.value=self.actor.value=self.start.value=self.end.value=''
        self._relation={'operation_id':event['operation_id']} if operation else {'asset_id':event['asset_id']}
        self.context.value=('Cambios de la misma operación: ' if operation else 'Historial del activo: ')+(
            event['entity_code_snapshot'] if operation else event['asset_code'])
        self.context.visible=True
        self.reload()

    def _detail(self,event):
        comparison=ft.Column(spacing=12)
        unchanged=ft.Checkbox(label='Mostrar también campos sin cambios',value=False,visible=event['before'] is not None)
        def render(change=None):
            comparison.controls=[ft.Container(padding=16,bgcolor='#FFFFFF',border_radius=10,content=ft.Column([
                ft.Text(label,weight=ft.FontWeight.BOLD),
                ft.ResponsiveRow([
                    ft.Column([ft.Text('Antes',weight=ft.FontWeight.BOLD),ft.Text(old,selectable=True)],col={'xs':12,'md':6}),
                    ft.Column([ft.Text('Después',weight=ft.FontWeight.BOLD),ft.Text(new,selectable=True)],col={'xs':12,'md':6}),
                ],spacing=20,run_spacing=12),
            ],spacing=10)) for label,old,new in snapshot_fields(event,unchanged.value)]
            if change is not None:
                self.page.update()
        unchanged.on_change=render
        render()
        introduction='Estado inicial al activar Historial; no reconstruye hechos anteriores.' if event['origin']=='initial_snapshot' else (
            'Evento automático del sistema.' if event['origin']=='automatic' else 'Operación realizada desde la aplicación.')
        content=ft.Column([
            ft.Text(introduction),
            ft.Text(f"Registro: {event['entity_code_snapshot']} · {MODULE_LABELS[event['module']]}"),
            ft.Text(f"Activo relacionado (referencia actual): {event['asset_code']} · {event['asset_description']}",selectable=True),
            ft.Text(f"Registrado: {local_time(event['recorded_at_utc'])} (Colombia) · Realizado por: {event['actor_label']}",selectable=True),
            ft.Text(f"Fecha efectiva: {event['effective_on'] or 'No aplica'}"),
            ft.Text(f"Motivo: {event['reason_text'] or 'Sin motivo adicional'}",selectable=True),
            unchanged,comparison,
        ],spacing=16,scroll=ft.ScrollMode.AUTO,tight=True)
        width=min(950,max(280,(getattr(self.page,'width',None) or 1100)-100))
        height=min(650,max(260,(getattr(self.page,'height',None) or 850)-220))
        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text(EVENT_LABELS[event['event_type']]),content=ft.Container(width=width,height=height,content=content),
            actions=[ft.TextButton('Historial del activo',icon=ft.Icons.HISTORY,on_click=lambda e:self._related(event)),
                ft.TextButton('Ver operación completa',icon=ft.Icons.ACCOUNT_TREE,on_click=lambda e:self._related(event,True)),
                ft.TextButton('Cerrar',on_click=lambda e:self.page.pop_dialog())]))
