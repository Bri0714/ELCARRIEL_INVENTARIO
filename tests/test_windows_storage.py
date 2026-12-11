from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

import database


class WindowsStorageTests(unittest.TestCase):
    def test_source_checkout_keeps_its_existing_data_directory(self):
        with patch.dict(os.environ, {"ELCARRIEL_DATA_DIR": ""}), patch.object(sys, "frozen", False, create=True):
            self.assertEqual(database.resolve_database_path(), database.BASE_DIR / "data" / "inventario_sistemas.db")

    def test_packaged_default_uses_local_user_storage(self):
        local_app_data = database.BASE_DIR / "test_localappdata"
        with patch.dict(os.environ, {"ELCARRIEL_DATA_DIR": "", "LOCALAPPDATA": str(local_app_data)}):
            with patch.object(sys, "frozen", True, create=True):
                self.assertEqual(database.resolve_database_path(),
                                 local_app_data / "ElCarriel" / "Inventario" / "inventario_sistemas.db")

    def test_pilot_override_must_be_absolute(self):
        with patch.dict(os.environ, {"ELCARRIEL_DATA_DIR": "relative"}):
            with self.assertRaises(ValueError):
                database.resolve_database_path()
        pilot = Path(database.BASE_DIR) / "pilot_data"
        with patch.dict(os.environ, {"ELCARRIEL_DATA_DIR": str(pilot)}):
            self.assertEqual(database.resolve_database_path(), pilot / "inventario_sistemas.db")
