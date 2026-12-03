"""Comprueba las rutas por capas y la compatibilidad con el esquema ya instalado."""

from pathlib import Path
import unittest

from history_models import Actor
from migrations.history_v1 import CHECKSUM, VERSION
from repositories.history_repository import HistoryRepository
from repositories.sqlite_history_repository import SQLiteHistoryRepository
from services.history_service import HistoryWriter, HistoryQueryService


class HistoryStructureTests(unittest.TestCase):
    def test_repository_contract_is_separate_from_sqlite(self):
        self.assertEqual(HistoryRepository.__module__, 'repositories.history_repository')
        self.assertEqual(SQLiteHistoryRepository.__module__, 'repositories.sqlite_history_repository')
        self.assertTrue(issubclass(SQLiteHistoryRepository, HistoryRepository))

    def test_services_and_models_use_the_new_layers(self):
        self.assertEqual(Actor.__module__, 'history_models')
        self.assertEqual(HistoryWriter.__module__, 'services.history_service')
        self.assertEqual(HistoryQueryService.__module__, 'services.history_service')
        self.assertFalse((Path(__file__).resolve().parents[1] / 'history').exists())

    def test_v1_schema_remains_identical_to_the_installed_version(self):
        # fix: mover la migración no debe alterar su SQL ni invalidar bases existentes.
        self.assertEqual(VERSION, 1)
        self.assertEqual(CHECKSUM, 'd394742e5178dd60ec3267d51c20bc84fff290a39275d1da543e9cf6dbbffdd1')


if __name__ == '__main__':
    unittest.main()
