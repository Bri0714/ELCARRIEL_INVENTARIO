from datetime import date
from io import BytesIO



class AssignmentExcelService:
    columnas = ("Asignación", "Código de activo", "Elemento", "Responsable", "Área",
                "Cantidad", "Fecha de entrega", "Estado", "Fecha de cierre", "Observaciones")

    def generar(self, filas):
        import xlsxwriter  # fix: diferir la carga del motor de Excel.
        if not filas:
            raise ValueError("No hay asignaciones para exportar.")
        salida = BytesIO()
        with xlsxwriter.Workbook(salida, {"in_memory": True}) as libro:
            hoja = libro.add_worksheet("Asignaciones")
            encabezado = libro.add_format({"bold": True, "font_color": "white", "bg_color": "#4C2914"})
            texto = libro.add_format({"text_wrap": True, "valign": "top"})
            fecha = libro.add_format({"num_format": "yyyy-mm-dd", "valign": "top"})
            for col, (nombre, ancho) in enumerate(zip(self.columnas, (17, 18, 44, 30, 24, 12, 20, 15, 20, 55))):
                hoja.set_column(col, col, ancho)
                hoja.write_string(0, col, nombre, encabezado)
            for fila, valores in enumerate(filas, 1):
                for col, valor in enumerate(valores):
                    if col in (6, 8) and valor:
                        hoja.write_datetime(fila, col, date.fromisoformat(valor), fecha)
                    elif col == 5 and valor < 10**15:
                        hoja.write_number(fila, col, valor)
                    else:
                        if hoja.write_string(fila, col, str(valor), texto) != 0:
                            raise ValueError("Un campo supera los límites de Excel. Revisa las observaciones.")
            hoja.set_row(0, 25)
            hoja.freeze_panes(1, 1)
            hoja.autofilter(0, 0, len(filas), len(self.columnas) - 1)
        return salida.getvalue()
