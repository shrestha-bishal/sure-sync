import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import package_cli


class PackageCliTests(unittest.TestCase):
    def test_release_archive_contains_primary_and_alias_executables(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            binary = root / "sure-sync-binary"
            output_dir = root / "release"
            binary.write_bytes(b"fake executable")

            with patch.object(
                sys,
                "argv",
                [
                    "package_cli",
                    "--binary",
                    str(binary),
                    "--target",
                    "test",
                    "--version",
                    "v1.0.0",
                    "--output-dir",
                    str(output_dir),
                ],
            ):
                package_cli.main()

            package_path = next(
                path
                for path in output_dir.glob("sure-sync-*")
                if path.name.endswith((".zip", ".tar.gz"))
            )
            if os.name == "nt":
                with zipfile.ZipFile(package_path) as package:
                    names = set(package.namelist())
            else:
                with tarfile.open(package_path, "r:gz") as package:
                    names = set(package.getnames())

        executable_suffix = ".exe" if os.name == "nt" else ""
        self.assertIn(f"sure-sync{executable_suffix}", names)
        self.assertIn(f"suresync{executable_suffix}", names)


if __name__ == "__main__":
    unittest.main()
