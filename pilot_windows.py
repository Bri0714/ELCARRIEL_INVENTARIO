"""Entrada del piloto. Su base es siempre una copia local separada."""
import json
import os
from pathlib import Path
import sys


DATA = Path(os.environ["LOCALAPPDATA"]) / "ElCarriel" / "Piloto" / "datos"
os.environ["ELCARRIEL_DATA_DIR"] = str(DATA)

if not (DATA / "inventario_sistemas.db").is_file():
    raise SystemExit("Prepara la copia de la base del piloto antes de abrir EL CARRIEL.")

if "--smoke-test" in sys.argv:
    from database import DATABASE_PATH, initialize_database
    from repositories.history_connection import connection
    from repositories.sqlite_report_repository import SQLiteReportRepository
    from services.asset_history_service import initialize_asset_history
    from services.operation_history_service import initialize_operation_history
    from services.report_pdf_service import create_report_pdf
    from services.report_service import OverdueLoanReport

    initialize_database()
    initialize_asset_history()
    initialize_operation_history()
    report = OverdueLoanReport(SQLiteReportRepository(DATABASE_PATH)).collect()
    logo = Path(__file__).resolve().parent / "assets" / "carriel.png"
    assert create_report_pdf(report, logo).startswith(b"%PDF-")
    with connection(DATABASE_PATH, readonly=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    version = Path(__file__).with_name("pilot_version.txt").read_text(encoding="utf-8").strip()
    (DATA.parent / f"smoke-{version}.json").write_text(
        json.dumps({"version": version, "sqlite": "ok", "pdf": "ok", "foreign_keys": "ok"}),
        encoding="utf-8",
    )
else:
    import main  # Ejecuta la entrada de escritorio existente.
