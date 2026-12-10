from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import database
from controllers.report_controller import ReportController
from repositories.sqlite_report_repository import SQLiteReportRepository
from services.report_service import COLOMBIA, OverdueLoanReport
from services.report_pdf_service import create_report_pdf
from views.report_view import ReportView
from tests.test_asset_history import FakePage

LOGO = Path(__file__).resolve().parents[1] / 'assets' / 'carriel.png'


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name)/'qa.db'
        with patch.object(database,'DATABASE_PATH',self.db):
            database.initialize_database()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""INSERT INTO assets(id,codigo,categoria,descripcion,cantidad,unidad,estado,disponibilidad,fecha_registro)
                        VALUES(1,'QA-001','Periféricos','Equipo QA & <texto>',30,'Unidad','Operativo','Disponible','2026-12-01')""")
            for index, due, state, returned, units, name in (
                (1,'2026-12-01','Activo',None,2,'Andrea Ríos'),
                (2,'2026-12-09','Vencido',None,3,'Daniel Rojas'),
                (3,'2026-12-10','Activo',None,4,'Persona QA'),
                (4,'2026-12-11','Activo',None,1,'Prorrogado'),
                (5,'2026-12-02','Entregado','2026-12-03',1,'Devuelto'),
            ):
                db.execute("""INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,estado_equipo_salida,
                    fecha_prestamo,fecha_vencimiento,estado,fecha_devolucion)
                    VALUES(?,1,?,'Entrega QA',?,'Operativo','2026-12-01',?,?,?)""",
                    (f'PRE-{index:06d}',name,units,due,state,returned))
        self.repository = SQLiteReportRepository(self.db)
        self.service = OverdueLoanReport(self.repository)
        self.controller = ReportController(self.service, LOGO)
        self.now=datetime(2026,12,10,9,tzinfo=COLOMBIA)

    def test_cutoff_and_readonly(self):
        before=self.db.read_bytes()
        result=self.service.collect(now=self.now)
        self.assertEqual([row[0] for row in result.rows],['PRE-000001','PRE-000002'])
        self.assertEqual(dict(result.metrics)['Unidades pendientes'],'5')
        self.assertEqual([row[-1] for row in result.rows],['9 días','1 día'])
        self.assertEqual(self.db.read_bytes(),before)

    def test_filters_and_invalid_range(self):
        result=self.service.collect('2026-12-09','2026-12-09','daniel','qa-001',now=self.now)
        self.assertEqual([row[0] for row in result.rows],['PRE-000002'])
        self.assertEqual(len(self.service.collect(code='pre-000001',now=self.now).rows),1)
        self.assertFalse(self.service.collect(responsible="' OR 1=1 --",now=self.now).rows)
        for start,end in [('2026-02-30',''),('2026-12-10','2026-12-09')]:
            with self.assertRaises(ValueError):
                self.service.collect(start,end,now=self.now)

    def test_pdf_and_empty_pdf(self):
        report=self.service.collect(now=self.now)
        for sample in (report,replace(report,rows=report.rows*30),self.service.collect(code='NO-EXISTE',now=self.now)):
            self.assertTrue(create_report_pdf(sample,LOGO).startswith(b'%PDF-'))

    def test_export_uses_preview_without_querying_again(self):
        preview = self.controller.preview_overdue_loans("", "", "", "QA-001")
        with patch.object(self.repository, "list_overdue_loans", side_effect=AssertionError("Consulta repetida")):
            with patch("controllers.report_controller.create_report_pdf", wraps=create_report_pdf) as render:
                self.assertTrue(self.controller.export_pdf(preview).startswith(b"%PDF-"))
                self.assertIs(render.call_args.args[0], preview)

    def test_view_uses_same_result_and_pages(self):
        view=ReportView(FakePage(), self.controller)
        view.build()
        view.report=self.service.collect(now=self.now)
        view._render()
        self.assertEqual(len(view.preview.content.rows),2)
        self.assertIn('Unidades pendientes: 5',view.summary.value)
