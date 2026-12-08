import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from core.helpers.file import archive_file


class ArchivePathTests(unittest.TestCase):
    def test_archive_path_sanitizes_bank_and_account_components(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            archive_root = Path(temporary_directory) / "processed"
            destination = Path(
                archive_file(
                    archive_root,
                    "../Example/Bank",
                    r"..\..\Checking",
                    "statement.ofx",
                    datetime(2026, 1, 1),
                    datetime(2026, 1, 31),
                )
            )

            relative_parts = destination.relative_to(archive_root).parts
            self.assertEqual(relative_parts[:2], ("_Example_Bank", "__Checking"))
            self.assertTrue(destination.is_relative_to(archive_root.resolve()))
            self.assertFalse((Path(temporary_directory) / "Example").exists())
            for component in relative_parts:
                self.assertNotIn("..", component)
                self.assertNotIn("/", component)
                self.assertNotIn("\\", component)

    def test_empty_or_reserved_components_are_safe_directory_names(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            archive_root = Path(temporary_directory) / "processed"
            destination = Path(
                archive_file(
                    archive_root,
                    "../..",
                    "CON",
                    "statement.ofx",
                )
            )

            relative_parts = destination.relative_to(archive_root).parts
            self.assertEqual(relative_parts[:2], ("unknown", "_CON"))
            self.assertTrue(
                os.path.commonpath(
                    (str(archive_root.resolve()), str(destination.resolve()))
                )
                == str(archive_root.resolve())
            )


if __name__ == "__main__":
    unittest.main()
