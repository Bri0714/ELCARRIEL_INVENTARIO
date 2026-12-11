"""Copias consistentes y verificadas de la base local."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import monotonic


def create_backup(source: Path, directory: Path) -> Path:
    if not source.is_absolute() or not source.is_file():
        raise ValueError("No se encuentra la base oficial.")
    if not directory.is_absolute() or directory.resolve() == source.parent.resolve():
        raise ValueError("La carpeta de respaldos debe ser absoluta y distinta de la de la base.")

    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = directory / f"inventario_sistemas-{timestamp}.db"
    with NamedTemporaryFile(dir=directory, suffix=".partial", delete=False) as pending:
        temporary = Path(pending.name)

    deadline = monotonic() + 60

    def check_deadline(_status: int, _remaining: int, _total: int) -> None:
        if monotonic() > deadline:
            raise TimeoutError("SQLite no pudo terminar el respaldo en el tiempo previsto.")

    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(temporary)) as copy:
                original.backup(copy, pages=128, progress=check_deadline)
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise RuntimeError("El respaldo no pasó la comprobación de integridad.")
                if copy.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("El respaldo contiene referencias inválidas.")
        temporary.rename(backup)
        return backup
    finally:
        temporary.unlink(missing_ok=True)

