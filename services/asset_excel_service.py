from datetime import datetime
from io import BytesIO

class AssetExcelService:

    def generar(self,activos:list)-> bytes:

        # validacion de los datos

        if not activos:
            raise ValueError(
                "No existen activos para exportar"
            )

        # PREPARAR LOS DATOS 

        datos = [
            {
                "CÓDIGO": asset.codigo or "",
                "CATEGORÍA": asset.categoria.descripcion,
                "ELEMENTO / DESCRIPCIÓN": asset.descripcion,
                "MARCA": asset.marca,
                "MODELO": asset.modelo,
                "SERIAL": asset.serial,
                "CANTIDAD": asset.cantidad,
                "UNIDAD": asset.unidad.value,
                "ESTADO": asset.estado.value,
                "DISPONIBILIDAD": (
                    asset.disponibilidad.value
                ),
                "ÁREA / UBICACIÓN": asset.ubicacion,
                "RESPONSABLE": asset.responsable,
                "OBSERVACIONES": asset.observaciones,
                "FECHA REGISTRO": asset.fecha_registro,
            }
            for asset in activos
        ]

        import xlsxwriter  # fix: cargar Excel solo al exportar.
        buffer = BytesIO()

        with xlsxwriter.Workbook(buffer, {"in_memory": True}) as workbook:
            worksheet = workbook.add_worksheet("Inventario")
            for fila, registro in enumerate(datos, start=1):
                for columna, valor in enumerate(registro.values()):
                    if isinstance(valor, str):  # fix: exportar los textos literalmente, incluso si parecen fórmulas.
                        worksheet.write_string(fila, columna, valor)
                    elif valor >= 10**15:  # fix: Excel pierde precisión a partir de 16 dígitos.
                        worksheet.write_string(fila, columna, str(valor))
                    else:
                        worksheet.write_number(fila, columna, valor)

            # ================================================
            # ENCABEZADO
            # ================================================

            formato_encabezado = (
                workbook.add_format(
                    {
                        "bold": True,
                        "font_color": "white",
                        "bg_color": "#263238",
                        "align": "center",
                        "valign": "vcenter",
                        "border": 1,
                    }
                )
            )

            for columna, nombre in enumerate(
                datos[0]
            ):

                worksheet.write(
                    0,
                    columna,
                    nombre,
                    formato_encabezado,
                )

            # ================================================
            # ANCHO DE COLUMNAS
            # ================================================

            worksheet.set_column("A:A", 16)
            worksheet.set_column("B:B", 22)
            worksheet.set_column("C:C", 35)
            worksheet.set_column("D:F", 20)
            worksheet.set_column("G:J", 18)
            worksheet.set_column("K:L", 25)
            worksheet.set_column("M:M", 40)
            worksheet.set_column("N:N", 18)

            # Encabezado fijo
            worksheet.freeze_panes(
                1,
                0,
            )

            # Filtros
            worksheet.autofilter(
                0,
                0,
                len(datos),
                len(datos[0]) - 1,
            )

        return buffer.getvalue()
