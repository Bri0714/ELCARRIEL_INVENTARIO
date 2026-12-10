"""Plantilla corporativa compartida por reportes con diferentes columnas."""
from io import BytesIO
from xml.sax.saxutils import escape


def create_report_pdf(report, logo):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    brown, green = colors.HexColor("#4C2914"), colors.HexColor("#365719")
    gold, pale = colors.HexColor("#F0D381"), colors.HexColor("#F2F6EC")
    width, height = landscape(A4)
    margin = 36
    usable = width - 2 * margin
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=(width, height), leftMargin=margin-6, rightMargin=margin-6,
                            topMargin=151, bottomMargin=54, title=report.title, author="EL CARRIEL")
    image = ImageReader(str(logo))

    def decorate(canvas, document):
        canvas.setFillColor(gold)
        canvas.rect(0, height-10, width, 10, fill=1, stroke=0)
        canvas.drawImage(image, margin, height-115, 100, 86, mask="auto", preserveAspectRatio=True, anchor="c")
        canvas.setFillColor(green)
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(155, height-52, "EL CARRIEL  /  ÁREA DE SISTEMAS")
        canvas.setFillColor(brown)
        canvas.setFont("Helvetica-Bold", 26)
        canvas.drawString(155, height-82, report.title)
        canvas.setFont("Helvetica", 12)
        canvas.drawString(155, height-103, report.subtitle)
        canvas.setStrokeColor(green)
        canvas.line(margin, height-144, width-margin, height-144)
        canvas.setStrokeColor(gold)
        canvas.line(margin, 47, width-margin, 47)
        canvas.setFont("Helvetica", 9)
        stamp = report.generated.strftime("%d/%m/%Y %H:%M")
        canvas.drawString(margin, 30, f"Fuente: {report.source}   |   Generado: {stamp} (Colombia)")
        canvas.drawRightString(width-margin, 30, f"Página {document.page}")

    def paragraph(value, size=10, color=brown, bold=False, alignment=0):
        style = ParagraphStyle("report", fontName="Helvetica-Bold" if bold else "Helvetica",
                               fontSize=size, leading=size+3, textColor=color, alignment=alignment)
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    metrics = Table([[paragraph(label.upper(), 9, green, True) for label, value in report.metrics],
                     [paragraph(value, 23, brown, True) for label, value in report.metrics]],
                    colWidths=[usable/len(report.metrics)] * len(report.metrics))
    metrics.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),pale),
        ("LEFTPADDING",(0,0),(-1,-1),14), ("TOPPADDING",(0,0),(-1,-1),10),
        ("BOTTOMPADDING",(0,0),(-1,-1),8),
        ("INNERGRID",(0,0),(-1,-1),0, pale),
        *[("LINEAFTER",(i,0),(i,-1),12,colors.white) for i in range(len(report.metrics)-1)]]))
    story = [metrics, Spacer(1,14), paragraph("Filtros aplicados", 10, brown, True),
             paragraph("   |   ".join(report.filters)), Spacer(1,11),
             paragraph(report.detail_title,14,brown,True), Spacer(1,8)]
    widths = [col.width * usable / sum(item.width for item in report.columns) for col in report.columns]
    if report.rows:
        table = LongTable([[paragraph(col.label,9,colors.white,True,2 if col.alignment=="RIGHT" else 0)
                            for col in report.columns]] + [
            [paragraph(value,alignment=2 if col.alignment=="RIGHT" else 0)
             for value,col in zip(row,report.columns)] for row in report.rows],
            colWidths=widths, repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,0),brown), ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.HexColor("#F8F5EE"),colors.white]),
            ("LINEBELOW",(0,1),(-1,-1),0.35,colors.HexColor("#E2DBCE")),
            ("VALIGN",(0,0),(-1,-1),"MIDDLE"), ("TOPPADDING",(0,0),(-1,-1),9),
            ("BOTTOMPADDING",(0,0),(-1,-1),9),
        ]))
        story.append(table)
    else:
        story.append(paragraph(report.empty_message))
    story.extend([Spacer(1,12),paragraph(f"Criterio: {report.criterion}",9)])
    doc.build(story,onFirstPage=decorate,onLaterPages=decorate)
    return output.getvalue()
