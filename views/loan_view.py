from datetime import date
import logging, sqlite3, asyncio
import flet as ft
import flet_datatable2 as fdt  # fix: conservar scroll horizontal y cabecera fija del estándar de tablas.
from models import EstadoActivo, EstadoPrestamo
from views.table_pager import TablePager
from services.asset_request_service import AssetRequest as OperationRequest
from history_errors import HistoryError


class LoanView:
    def __init__(self,page,controller):
        self.page,self.controller=page,controller
        self._history_request = OperationRequest()  # fix: reintentar sin duplicar el préstamo.
        self.assets={}; self.items=[]; self.aviso=ft.Text(); self.regular_ok=ft.Checkbox(label='Confirmo que revisé el equipo en estado Regular',visible=False)
        self.asset=ft.Dropdown(label='Activo',editable=True,enable_filter=True,on_select=self._asset_selected)
        self.responsible=ft.TextField(label='Responsable que recibe'); self.deliverer=ft.TextField(label='Persona que entrega')
        self.qty=ft.TextField(label='Cantidad',value='1'); self.start=ft.TextField(label='Fecha del préstamo',value=date.today().isoformat())
        self.due=ft.TextField(label='Fecha prevista de devolución',value=date.today().isoformat())
        self.condition=ft.Dropdown(label='Estado físico al entregar',options=[ft.DropdownOption(key=x.value,text=x.value) for x in EstadoActivo])
        self.notes=ft.TextField(label='Observaciones',multiline=True,min_lines=1,max_lines=3)
        self.confirm=ft.Checkbox(label='Confirmo la condición física del activo')
        self.save=ft.FilledButton('Registrar préstamo',icon=ft.Icons.ADD,on_click=self._save)
        self.search=ft.TextField(label='Buscar por código, activo o responsable',prefix_icon=ft.Icons.SEARCH,on_change=self._filter)
        self.pager=TablePager(self._page_changed)  # fix: callback síncrono para dibujar la página.
        self._notice_version = 0
        self._saving = False
        headings=(('Préstamo',130),('Activo',300),('Responsable',190),('Entregó',180),('Cantidad',90),('Condición salida',150),('Estado',120),('Vence',130),('Devuelto',130),('Acciones',210))
        self.table=fdt.DataTable2(height=390,min_width=sum(w for _,w in headings),column_spacing=20,horizontal_margin=14,
            fixed_top_rows=1,fixed_left_columns=1,visible_horizontal_scroll_bar=True,visible_vertical_scroll_bar=True,
            heading_row_color=ft.Colors.with_opacity(0.8,'#4C2914'),
            heading_text_style=ft.TextStyle(color=ft.Colors.WHITE,weight=ft.FontWeight.BOLD),
            columns=[fdt.DataColumn2(label=ft.Text(label),fixed_width=width) for label,width in headings],
            empty=ft.Text('No hay préstamos para mostrar.'))
        self.editing=None
        self._options_signature = None  # fix: evitar recrear opciones sin cambios.

    def build(self):
        self.reload()
        for control in (self.asset,self.responsible,self.deliverer,self.qty,self.start,self.due,self.condition,self.notes): control.col={'xs':12,'lg':6}
        return ft.Column([ft.Text('Préstamos',size=28,weight=ft.FontWeight.BOLD),
            ft.Text('Solo se prestan activos Disponibles o En bodega, sin asignaciones activas y en estado Nuevo, Operativo o Regular. Los equipos regulares requieren confirmación.'),
            ft.ResponsiveRow([self.asset,self.responsible,self.deliverer,self.qty,self.condition,self.start,self.due,self.notes,self.regular_ok,self.confirm],spacing=18,run_spacing=14),
            ft.Row([self.save,self.aviso],wrap=True),ft.Divider(),ft.Row([ft.Text('Préstamos registrados',size=22,weight=ft.FontWeight.BOLD),self.search,ft.IconButton(ft.Icons.REFRESH,tooltip='Actualizar',on_click=self._refresh)],wrap=True),
            self.table,self.pager.control],spacing=18,scroll=ft.ScrollMode.AUTO,expand=True)

    def reload(self):
        try:
            assets=self.controller.inventario(); self.assets={a.id:a for a in assets}
            # fix: conservar controles del selector cuando el inventario no cambió.
            options = [(str(a.id), f'{a.codigo} · {a.descripcion} · {a.disponibilidad.value} · {a.estado.value}') for a in assets]
            if options != self._options_signature:
                self.asset.options = [ft.DropdownOption(key=k, text=t) for k, t in options]
                self._options_signature = options
            self.items=self.controller.listar(); self._render(None)
            self.save.disabled=False
        except Exception:
            logging.exception('No se pudo cargar Préstamos'); self.save.disabled=True
            self.aviso.value='No se pudieron cargar los datos. Pulsa Actualizar para reintentar.'

    async def _asset_selected(self,e):
        a=self.assets.get(int(self.asset.value)) if self.asset.value and self.asset.value.isdecimal() else None
        self.regular_ok.visible=bool(a and a.estado==EstadoActivo.REGULAR)
        self.regular_ok.value=False  # fix: la confirmación pertenece al activo seleccionado.
        self.confirm.value=False
        self.condition.value=a.estado.value if a else None
        self.confirm.label=f'Confirmo la condición {a.estado.value} observada al entregar' if a else 'Confirmo la condición física del activo'
        if a and a.estado not in (EstadoActivo.NUEVO,EstadoActivo.OPERATIVO,EstadoActivo.REGULAR):
            self.aviso.value=f'No se podrá prestar: el estado físico es {a.estado.value}.'
        else: self.aviso.value=''
        self.page.update()

    async def _save(self,e):
        if self._saving: return
        self._saving=True
        self.save.disabled=True  # fix: impedir doble envío mientras se registra.
        try:
            if not self.asset.value or not self.asset.value.isdecimal(): raise ValueError('Selecciona un activo de la lista.')
            if not self.confirm.value: raise ValueError('Confirma que revisaste la condición física del equipo.')
            a=self.assets[int(self.asset.value)]
            payload = dict(asset_id=a.id, responsable=self.responsible.value or '', entrega=self.deliverer.value or '',
                           cantidad=self.qty.value, condicion=self.condition.value or a.estado.value,
                           inicio=self.start.value, vencimiento=self.due.value, notas=self.notes.value or '',
                           aceptar_regular=self.regular_ok.value)
            loan=await asyncio.to_thread(self.controller.registrar, **payload,
                operation_id=self._history_request.identify(payload))
            self.aviso.value=f'Préstamo {loan.codigo} registrado.'
            self.asset.value=None; self.responsible.value=self.deliverer.value=self.notes.value=''; self.qty.value='1'; self.confirm.value=False; self.regular_ok.value=False
            # fix: limpiar también fechas, condición, búsqueda y página tras guardar.
            self.condition.value=None
            self.start.value=self.due.value=date.today().isoformat()
            self.regular_ok.visible=False
            self._history_request.clear()  # fix: liberar el token solo después de confirmar y limpiar.
            self.confirm.label='Confirmo la condición física del activo'
            self.search.value=''
            self.pager.numero=0
            self.reload()
        except HistoryError as ex:
            logging.exception("No se pudo guardar el préstamo y su historial"); self.aviso.value=str(ex)
        except ValueError as ex: self.aviso.value=str(ex)
        except sqlite3.Error:
            logging.exception('Error guardando préstamo'); self.aviso.value='No se pudo guardar en la base de datos. Actualiza e intenta de nuevo.'
        except Exception:
            logging.exception('Error inesperado en Préstamos'); self.aviso.value='No se pudo completar la operación. Contacta a Sistemas.'
        finally:
            self._saving=False
            self.save.disabled=False
        self.page.update()
        self._schedule_notice()

    def _render(self,e=None):  # fix: reload y TablePager deben ejecutar el dibujo, no crear una corutina sin esperar.
        query=(self.search.value or '').casefold().strip(); pairs=[]
        for loan in self.items:
            a=self.assets.get(loan.asset_id); searchable=' '.join([loan.codigo or '',loan.responsable,a.codigo if a else '',a.descripcion if a else '']).casefold()
            if query and query not in searchable: continue
            pairs.append((loan,a))
        page=self.pager.seleccionar(pairs); rows=[]
        for loan,a in page:
            actions=[]
            if loan.estado in (EstadoPrestamo.ACTIVO,EstadoPrestamo.VENCIDO):
                actions=[ft.TextButton('Editar',icon=ft.Icons.EDIT,data=loan.id,on_click=self._edit),ft.TextButton('Recibir',icon=ft.Icons.CHECK,data=loan.id,on_click=self._return_prompt)]
            rows.append(fdt.DataRow2(cells=[ft.DataCell(ft.Text(loan.codigo)),ft.DataCell(ft.Text(f'{a.codigo} · {a.descripcion}' if a else 'Activo no encontrado')),
                ft.DataCell(ft.Text(loan.responsable)),ft.DataCell(ft.Text(loan.persona_entrega)),ft.DataCell(ft.Text(str(loan.cantidad)),),ft.DataCell(ft.Text(loan.estado_equipo_salida.value)),ft.DataCell(ft.Text(loan.estado.value)),ft.DataCell(ft.Text(loan.fecha_vencimiento)),ft.DataCell(ft.Text(loan.fecha_devolucion or '—')),ft.DataCell(ft.Row(actions))]))
        self.table.rows=rows

    def _page_changed(self):
        self._render()
        self.page.update()

    def _filter(self,e):
        self.pager.numero=0
        self._page_changed()

    def _schedule_notice(self):
        # fix: los avisos caducan sin que un temporizador anterior borre uno nuevo.
        self._notice_version+=1
        self.page.run_task(self._clear_notice,self._notice_version)

    async def _clear_notice(self,version):
        await asyncio.sleep(6)
        if version==self._notice_version:
            self.aviso.value=''
            self.page.update()

    async def _edit(self,e):
        try:
            loan=self.controller.repository.obtener_por_id(e.control.data)
        except HistoryError as error:
            self.aviso.value=str(error); self.page.update(); self._schedule_notice(); return
        if not loan: self.aviso.value='El préstamo no existe o ya se cerró.'; self.page.update(); return
        responsable=ft.TextField(label='Responsable',value=loan.responsable,prefix_icon=ft.Icons.PERSON)
        entrega=ft.TextField(label='Persona que entregó',value=loan.persona_entrega,prefix_icon=ft.Icons.BADGE)
        vence=ft.TextField(label='Fecha prevista de devolución',value=loan.fecha_vencimiento,hint_text='AAAA-MM-DD')
        notas=ft.TextField(label='Observaciones',value=loan.observaciones,multiline=True,min_lines=2,max_lines=4,prefix_icon=ft.Icons.NOTES)
        motivo=ft.TextField(label='Motivo del cambio (obligatorio)',multiline=True,min_lines=2,max_lines=3,prefix_icon=ft.Icons.EDIT_NOTE)
        dialog_error=ft.Text(color=ft.Colors.RED_700)  # fix: error visible dentro del diálogo.
        request = OperationRequest()
        completed = False
        async def save_edit(ev):
            nonlocal completed
            if completed: return  # fix: un clic encolado después del éxito no vuelve a guardar.
            try:
                payload = dict(loan_id=loan.id, responsable=responsable.value, entrega=entrega.value,
                               vence=vence.value, notas=notas.value, motivo=motivo.value)
                updated=self.controller.editar(**payload, operation_id=request.identify(payload))
                completed = True
                self.aviso.value=f'{updated.codigo} actualizado. Estado: {updated.estado.value}.'; self.page.pop_dialog(); self.reload(); self.page.update(); self._schedule_notice()
            except (HistoryError, ValueError) as ex: dialog_error.value=str(ex); self.page.update()
            except Exception:
                logging.exception('Error en operación de préstamo')
                dialog_error.value='No se pudo guardar. Actualiza los datos y vuelve a intentarlo.'; self.page.update()
        # fix: diálogo adaptable, campos amplios y altura ajustada al contenido.
        for campo in (responsable,entrega): campo.col={'xs':12,'md':6}
        vence.col=12
        form=ft.ResponsiveRow([responsable,entrega,vence,notas,motivo],spacing=20,run_spacing=18)
        width=min(720,max(280,(getattr(self.page,'width',None) or 900)-100))
        dlg=ft.AlertDialog(title=ft.Text(f'Editar {loan.codigo}'),content=ft.Container(width=width,content=ft.Column([ft.Text('La ampliación del plazo mantiene el equipo en préstamo.'),form,dialog_error],tight=True,spacing=18,scroll=ft.ScrollMode.AUTO)),actions=[ft.TextButton('Cancelar',on_click=lambda ev:self.page.pop_dialog()),ft.FilledButton('Guardar cambios',icon=ft.Icons.SAVE,on_click=save_edit)])
        self.page.show_dialog(dlg)

    async def _return_prompt(self,e):
        try:
            loan=self.controller.repository.obtener_por_id(e.control.data)
        except HistoryError as error:
            self.aviso.value=str(error); self.page.update(); self._schedule_notice(); return
        if not loan:
            self.aviso.value='El préstamo no existe o ya se cerró.'; self.page.update(); return
        condition=ft.Dropdown(label='Estado físico al recibir',options=[ft.DropdownOption(key=x.value,text=x.value) for x in EstadoActivo],value=loan.estado_equipo_salida.value)
        notes=ft.TextField(label='Observaciones de devolución',multiline=True)
        dialog_error=ft.Text(color=ft.Colors.RED_700)  # fix: error visible dentro del diálogo.
        request = OperationRequest()
        completed = False
        async def close(ev):
            nonlocal completed
            if completed: return  # fix: confirmar la devolución una sola vez.
            try:
                payload = dict(loan_id=loan.id, condicion=condition.value, notas=notes.value or '')
                item=self.controller.devolver(**payload, operation_id=request.identify(payload))
                completed = True
                self.aviso.value=f'{item.codigo} recibido y cerrado.'; self.page.pop_dialog(); self.reload(); self.page.update(); self._schedule_notice()
            except (HistoryError, ValueError) as ex: dialog_error.value=str(ex); self.page.update()
            except Exception:
                logging.exception('Error en operación de préstamo')
                dialog_error.value='No se pudo guardar. Actualiza los datos y vuelve a intentarlo.'; self.page.update()
        self.page.show_dialog(ft.AlertDialog(title=ft.Text(f'Recibir {loan.codigo}'),content=ft.Column([condition,notes,dialog_error],tight=True),actions=[ft.TextButton('Confirmar devolución',on_click=close),ft.TextButton('Cancelar',on_click=lambda ev:self.page.pop_dialog())]))

    async def _refresh(self,e): self.reload(); self.page.update()
