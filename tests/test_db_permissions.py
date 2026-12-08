import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine

from core import db


class DatabasePermissionTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX mode bits do not enforce Windows ACLs")
    def test_init_db_restricts_new_and_existing_database_permissions(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                with tempfile.TemporaryDirectory() as temporary_directory:
                    database_path = Path(temporary_directory) / "sure-sync.db"
                    if existing:
                        database_path.touch()
                        database_path.chmod(0o644)
                    test_engine = create_engine(
                        f"sqlite:///{database_path.as_posix()}"
                    )
                    try:
                        with (
                            patch.object(db, "DB_PATH", str(database_path)),
                            patch.object(db, "engine", test_engine),
                            patch.object(db, "_migrate_legacy_account_table"),
                        ):
                            db.init_db()

                        self.assertEqual(
                            database_path.stat().st_mode & 0o777,
                            0o600,
                        )
                    finally:
                        test_engine.dispose()


if __name__ == "__main__":
    unittest.main()
