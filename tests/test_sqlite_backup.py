from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from services.sqlite_backup import create_backup


class SQLiteBackupTests(unittest.TestCase):
    def test_restore_with_wal_and_preserve_source(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "inventario_sistemas.db"
            with closing(sqlite3.connect(source)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE assets (id INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO assets VALUES (42)")
                db.commit()
                original = source.read_bytes()
                backup = create_backup(source, root / "backups")
                with closing(sqlite3.connect(backup)) as restored:
                    self.assertEqual(restored.execute("SELECT id FROM assets").fetchall(), [(42,)])
                self.assertEqual(source.read_bytes(), original)

    def test_invalid_references_leave_no_published_backup(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "inventario_sistemas.db"
            with closing(sqlite3.connect(source)) as db:
                db.executescript("CREATE TABLE p (id PRIMARY KEY); CREATE TABLE c (id REFERENCES p(id)); INSERT INTO c VALUES (1);")
            with self.assertRaises(RuntimeError):
                create_backup(source, root / "backups")
            self.assertEqual(list((root / "backups").iterdir()), [])

