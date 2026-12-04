import logging
import flet as ft

from models import EstadoActivo
from services.asset_actions import AssetActions
from services.asset_request_service import AssetRequest
from history_errors import HistoryError


def abrir_accion(page, activo, baja, actualizar):
    servicio = AssetActions()
    request = AssetRequest()  # fix: evitar duplicados al reintentar la misma acción.
    completado = False
    try:
        original = servicio.consultar(activo.id)
    except Exception:
        logging.exception("No se pudo consultar el activo")
        page.show_dialog(ft.SnackBar(content=ft.Text("No se pudo abrir la ficha. Actualiza e intenta nuevamente.")))
        return
    ficha, asignaciones = original
    aviso = ft.Text(color=ft.Colors.RED, visible=False)
    controles = [ft.Text(f"{ficha['codigo']} · {ficha['descripcion']}"),
                 ft.Text(f"Serial: {ficha['serial'] or 'Sin registrar'} · Cantidad actual: {ficha['cantidad']}")]
    if ficha["causa_baja"]:
        controles.append(ft.Text(f"Última baja: {ficha['fecha_baja']} · {ficha['causa_baja']} · {ficha['detalle_baja']}"))
    retirado = ficha["disponibilidad"] == "Dado de baja"
    def cerrar(event):
        page.pop_dialog()

    botones = [ft.TextButton("Cerrar" if retirado else "Volver", on_click=cerrar)]
    if baja and not retirado:
        cantidad = ft.TextField(label="Cantidad a retirar", value="1", prefix_icon=ft.Icons.NUMBERS)
        causa = ft.Dropdown(label="Causa de baja", leading_icon=ft.Icons.INFO_OUTLINE,
                            options=[ft.DropdownOption(key=c) for c in servicio.causas])
        detalle = ft.TextField(label="Detalle obligatorio", multiline=True, min_lines=2, max_lines=4,
                               prefix_icon=ft.Icons.NOTES)
        # fix: distribuir cantidad y causa en una fila y dar al detalle todo el ancho.
        cantidad.col = {"xs": 12, "sm": 4}
        causa.col = {"xs": 12, "sm": 8}
        causa.expanded_insets = ft.Padding.all(0)
        controles.append(ft.ResponsiveRow(
            [cantidad, causa, detalle], spacing=16, run_spacing=16,
            breakpoints={"xs": 0, "sm": 520},
        ))
        if asignaciones:
            controles.append(ft.Text("Al retirar todas las unidades se cerrarán por baja estas asignaciones: " +
                                     ", ".join(f"{a['codigo']} · {a['responsable']} ({a['cantidad']})" for a in asignaciones)))
        def guardar():
            payload = dict(causa=causa.value, detalle=detalle.value or '', cantidad=cantidad.value or '')
            servicio.retirar(activo, original, **payload, operation_id=request.identify(payload))
    elif not retirado:
        campos = {}
        for clave, etiqueta, icono in (
            ("descripcion", "Descripción", ft.Icons.DESCRIPTION), ("marca", "Marca", ft.Icons.LABEL),
            ("modelo", "Modelo", ft.Icons.DEVICES), ("serial", "Serial", ft.Icons.TAG),
            ("observaciones", "Observaciones", ft.Icons.NOTES)):
            campos[clave] = ft.TextField(label=etiqueta, prefix_icon=icono, value=ficha[clave],
                                         multiline=clave == "observaciones")
        estado = ft.Dropdown(label="Estado físico", leading_icon=ft.Icons.BUILD, value=ficha["estado"],
                             options=[ft.DropdownOption(key=e.value) for e in EstadoActivo])
        motivo = ft.TextField(label="Motivo de la edición", prefix_icon=ft.Icons.NOTES)
        # fix: distribuir los datos técnicos en pares y reservar el ancho para textos largos.
        for campo in (campos["marca"], campos["modelo"], campos["serial"], estado):
            campo.col = {"xs": 12, "sm": 6}
        campos["observaciones"].min_lines = 2
        campos["observaciones"].max_lines = 4
        estado.expanded_insets = ft.Padding.all(0)
        controles.append(ft.ResponsiveRow(
            [campos["descripcion"], campos["marca"], campos["modelo"], campos["serial"],
             estado, campos["observaciones"], motivo],
            spacing=16, run_spacing=16, breakpoints={"xs": 0, "sm": 520},
        ))
        def guardar():
            payload = dict(estado=estado.value, motivo=motivo.value or '',
                           **{k: campo.value or '' for k, campo in campos.items()})
            servicio.editar(activo, original, **payload, operation_id=request.identify(payload))

    if not retirado:
        async def confirmar(event):
            nonlocal completado
            if completado:  # fix: ignorar un segundo clic ya encolado tras guardar.
                return
            try:
                guardar()
            except HistoryError as error:
                logging.exception('No se pudo guardar la acción y su historial')
                aviso.value = str(error)
            except ValueError as error:
                aviso.value = str(error)
            except Exception:
                logging.exception("Error al modificar el activo")
                aviso.value = "No se pudo guardar. Revisa el acceso a la base y vuelve a intentar."
            else:
                completado = True
                page.pop_dialog()
                actualizar()
                return
            aviso.visible = True
            page.update()
        botones.append(ft.FilledButton("Confirmar baja" if baja else "Guardar cambios",
                                       icon=ft.Icons.REMOVE_CIRCLE_OUTLINE if baja else ft.Icons.SAVE,
                                       on_click=confirmar))
    # fix: ajustar edición y baja al contenido, con las acciones visibles al desplazarse.
    page.show_dialog(ft.AlertDialog(modal=True, scrollable=True, title=ft.Text("Ficha de baja" if retirado else
                                     ("Dar de baja" if baja else "Editar activo")),
                     content=ft.Column([*controles, aviso], tight=True, width=680, spacing=14,
                                       horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                     actions=botones))
