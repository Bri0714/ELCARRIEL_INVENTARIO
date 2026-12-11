"""Punto de entrada de la edición de escritorio de producción."""
import json
import os
from pathlib import Path
import sys

from services.sqlite_backup import create_backup


def run() -> None:
    config = Path(os.environ["LOCALAPPDATA"]) / "ElCarriel" / "Produccion" / "config.json"
    settings = json.loads(config.read_text(encoding="utf-8-sig"))
    database = Path(settings["database"])
    if not database.is_absolute() or database.name != "inventario_sistemas.db" or not database.is_file():
        raise ValueError("La base oficial configurada no existe o su ruta es inválida.")

    args = sys.argv[1:]
    if args == ["--backup"]:
        create_backup(database, Path(settings["backups"]))
        return
    if args:
        raise ValueError("Opción desconocida.")
    # fix: la edición de producción usa la base oficial configurada incluso tras actualizar.
    os.environ["ELCARRIEL_DATA_DIR"] = str(database.parent)
    import main  # noqa: F401


if __name__ == "__main__":
    run()

