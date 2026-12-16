import base64
import contextlib
import io
import os
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dotenv import dotenv_values

from sure_sync import cli


class CliTests(unittest.TestCase):
    def test_version_options_print_the_package_version(self):
        for option in ("-v", "--version"):
            output = io.StringIO()
            with self.subTest(option=option):
                with (
                    contextlib.redirect_stdout(output),
                    self.assertRaises(SystemExit) as raised,
                ):
                    cli.main([option])

                self.assertEqual(raised.exception.code, 0)
                self.assertEqual(
                    output.getvalue(),
                    f"sure-sync {cli.__version__}\n",
                )

    def test_worker_commands_accept_transaction_table_option(self):
        process_args = cli.build_parser().parse_args(
            ["worker", "process", "--transactions"]
        )
        dry_run_args = cli.build_parser().parse_args(
            ["worker", "process", "--dry-run"]
        )
        watch_args = cli.build_parser().parse_args(
            ["worker", "watch", "--transactions", "--accounts"]
        )

        self.assertTrue(process_args.transactions)
        self.assertTrue(dry_run_args.dry_run)
        self.assertTrue(watch_args.transactions)
        self.assertTrue(watch_args.accounts)

    def test_simplefin_commands_accept_server_configuration(self):
        serve_args = cli.build_parser().parse_args([
            "simplefin",
            "serve",
            "--host",
            "0.0.0.0",
            "--port",
            "9001",
            "--public-base-url",
            "http://host.docker.internal:9001",
        ])
        token_args = cli.build_parser().parse_args([
            "simplefin",
            "token",
            "--public-base-url",
            "http://host.docker.internal:9001",
        ])

        self.assertEqual(serve_args.simplefin_command, "serve")
        self.assertEqual(serve_args.host, "0.0.0.0")
        self.assertEqual(serve_args.port, 9001)
        self.assertEqual(
            serve_args.public_base_url,
            "http://host.docker.internal:9001",
        )
        self.assertEqual(token_args.simplefin_command, "token")

    def test_simplefin_token_command_persists_and_prints_setup_token(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory) / "data"
            args = cli.build_parser().parse_args(["simplefin", "token"])

            with (
                patch.dict(
                    os.environ,
                    {
                        "SIMPLEFIN_PUBLIC_BASE_URL":
                            "http://host.docker.internal:9001",
                    },
                    clear=True,
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                result = cli._run_simplefin(args, data_directory)

            self.assertEqual(result, 0)
            setup_url = base64.b64decode(
                output.getvalue().strip()
            ).decode("utf-8")
            self.assertTrue(
                setup_url.startswith(
                    "http://host.docker.internal:9001/simplefin/claim/"
                )
            )
            self.assertTrue((data_directory / "simplefin-state.json").is_file())

    def test_simplefin_serve_uses_default_and_configured_network_settings(self):
        args = cli.build_parser().parse_args(["simplefin", "serve"])
        with (
            patch.dict(os.environ, {}, clear=True),
            patch(
                "sure_sync.simplefin_server.serve_simplefin"
            ) as serve_simplefin,
        ):
            result = cli._run_simplefin(args, Path("data"))

        self.assertEqual(result, 0)
        serve_simplefin.assert_called_once_with(
            Path("data"),
            "http://127.0.0.1:9001",
            "127.0.0.1",
            9001,
        )

    def test_remembered_home_is_used_when_no_home_option_is_given(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            home = root / "configured-home"
            pointer = root / "user-config" / "home"
            pointer.parent.mkdir()
            pointer.write_text(str(home), encoding="utf-8")

            with patch.object(cli, "_home_pointer_path", return_value=pointer):
                resolved = cli._resolve_home(None)

            self.assertEqual(resolved, home.resolve())

    def test_runtime_options_override_env_file_values(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            env_path = root / ".env"
            env_path.write_text(
                "API_KEY=file-key\n"
                "DATA_PATH=from-file\n"
                f"CONSUME_PATH={root / 'consume-from-file'}\n",
                encoding="utf-8",
            )
            args = cli.build_parser().parse_args(
                [
                    "--home",
                    str(root),
                    "--env",
                    str(env_path),
                    "--data",
                    str(root / "override-data"),
                    "accounts",
                    "list",
                ]
            )

            with patch.dict(os.environ, {"API_KEY": "shell-key"}, clear=True):
                paths = cli._resolve_runtime_paths(args)
                loaded_api_key = os.environ["API_KEY"]
                configured_data_path = os.environ["DATA_PATH"]

            self.assertEqual(loaded_api_key, "shell-key")
            self.assertEqual(paths["data"], (root / "override-data").resolve())
            self.assertEqual(configured_data_path, str(root / "override-data"))
            self.assertEqual(paths["config"], (root / "config.yml").resolve())
            self.assertEqual(
                paths["consume"],
                (root / "consume-from-file").resolve(),
            )

    def test_config_init_creates_shared_files_and_preserves_secret_permissions(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            home = root / "sure-sync"
            pointer = root / "user-config" / "home"
            args = cli.build_parser().parse_args(
                ["--home", str(home), "config", "init"]
            )

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(cli, "_home_pointer_path", return_value=pointer),
                patch.object(
                    cli,
                    "user_downloads_path",
                    return_value=str(root / "downloads"),
                ),
                patch("builtins.input", side_effect=["", "", ""]),
                patch("getpass.getpass", return_value="test-secret"),
            ):
                result = cli._initialize(args)

            self.assertEqual(result, 0)
            config_path = home / "config.yml"
            env_path = home / ".env"
            consume_path = root / "downloads" / "consume"
            self.assertEqual(config_path.read_text(encoding="utf-8"), "accounts: []\n")
            env_contents = env_path.read_text(encoding="utf-8")
            self.assertIn(
                "API_URL='http://localhost:3000/api/v1/'",
                env_contents,
            )
            self.assertIn("API_KEY=", env_contents)
            self.assertIn("test-secret", env_contents)
            parsed_env = dotenv_values(env_path)
            self.assertEqual(
                parsed_env["CONFIG_PATH"],
                str(config_path),
            )
            self.assertEqual(
                parsed_env["CONSUME_PATH"],
                str(consume_path),
            )
            self.assertTrue((home / "data").is_dir())
            self.assertTrue((consume_path / "processed").is_dir())
            self.assertTrue((consume_path / "failed").is_dir())
            self.assertEqual(pointer.read_text(encoding="utf-8").strip(), str(home))
            if os.name != "nt":
                self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(config_path.stat().st_mode & 0o777, 0o600)

    def test_config_init_does_not_overwrite_existing_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            home = Path(temporary_directory) / "sure-sync"
            home.mkdir()
            data_path = home / "data"
            data_path.mkdir()
            database_path = data_path / "sure-sync.db"
            database_path.touch()
            config_path = home / "config.yml"
            env_path = home / ".env"
            config_path.write_text("accounts: []\n# keep this\n", encoding="utf-8")
            env_path.write_text(
                f"API_KEY=existing\n"
                f"CONSUME_PATH={home / 'consume'}\n"
                f"DATA_PATH={home / 'data'}\n",
                encoding="utf-8",
            )
            args = cli.build_parser().parse_args(
                ["--home", str(home), "config", "init"]
            )

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(
                    cli,
                    "_home_pointer_path",
                    return_value=Path(temporary_directory) / "pointer",
                ),
                patch("builtins.input", return_value=""),
            ):
                result = cli._initialize(args)

            self.assertEqual(result, 0)
            self.assertEqual(
                config_path.read_text(encoding="utf-8"),
                "accounts: []\n# keep this\n",
            )
            self.assertIn("API_KEY=existing\n", env_path.read_text(encoding="utf-8"))
            if os.name != "nt":
                self.assertEqual(config_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(database_path.stat().st_mode & 0o777, 0o600)

    def test_config_init_can_be_cancelled_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            home = root / "sure-sync"
            args = cli.build_parser().parse_args(
                ["--home", str(home), "config", "init"]
            )

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(cli, "_home_pointer_path", return_value=root / "pointer"),
                patch.object(
                    cli,
                    "user_downloads_path",
                    return_value=str(root / "downloads"),
                ),
                patch("builtins.input", side_effect=["", "", "n"]),
                patch("getpass.getpass", return_value="test-secret"),
            ):
                result = cli._initialize(args)

            self.assertEqual(result, 0)
            self.assertFalse(home.exists())
            self.assertFalse((root / "pointer").exists())

    def test_accounts_list_displays_bank_id_and_account_number_separately(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "config.yml"
            config_path.write_text(
                "accounts:\n"
                "  - sure_account_id: 'sure-001'\n"
                "    bank_name: 'Example Bank'\n"
                "    account_id: 'acct-1234'\n"
                "    account_name: 'Everyday'\n"
                "    bank_id: 'bank-01'\n"
                "    opening_balance:\n"
                "      amount: '125.50'\n"
                "      date: '2026-06-30'\n",
                encoding="utf-8",
            )

            from core import account_config

            with (
                patch.object(account_config, "CONFIG_PATH", str(config_path)),
                patch("core.db.init_db"),
                patch(
                    "core.services.balance_service.get_balance",
                    return_value=SimpleNamespace(
                        amount=Decimal("125.50"),
                        as_of=date(2026, 6, 30),
                        source="estimated",
                    ),
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                cli._list_accounts()

            rendered = output.getvalue()
            self.assertIn("Bank ID", rendered)
            self.assertIn("Account number", rendered)
            self.assertIn("bank-01", rendered)
            self.assertIn("acct-1234", rendered)
            self.assertIn("Balance", rendered)
            self.assertIn("125.50", rendered)
            self.assertIn("2026-06-30", rendered)
            self.assertIn("estimated", rendered)
            self.assertNotIn("bank-01:acct-1234", rendered)

    def test_config_validate_checks_mapping_against_sure_accounts(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            config_path = root / "config.yml"
            config_path.write_text(
                "accounts:\n"
                "  - sure_account_id: 'sure-001'\n"
                "    bank_name: 'Example Bank'\n"
                "    account_id: 'acct-1234'\n"
                "    account_name: 'Everyday'\n"
                "    bank_id: 'bank-01'\n",
                encoding="utf-8",
            )
            data_path = root / "data"
            consume_path = root / "consume"
            data_path.mkdir()
            consume_path.mkdir()
            paths = {
                "config": config_path,
                "data": data_path,
                "consume": consume_path,
            }

            from core import account_config
            from core.clients.api_client import ApiClient

            with (
                patch.object(account_config, "CONFIG_PATH", str(config_path)),
                patch.dict(
                    os.environ,
                    {
                        "API_URL": "https://sure.example/api/v1/",
                        "API_KEY": "test-key",
                    },
                    clear=True,
                ),
                patch.object(
                    ApiClient,
                    "get_accounts",
                    return_value=[{"id": "sure-001"}],
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                result = cli._validate_config(paths)

            self.assertEqual(result, 0)
            self.assertIn("WARNING:", output.getvalue())
            self.assertIn("treating it as 'none'", output.getvalue())
            self.assertIn("Configuration is valid.", output.getvalue())

    def test_config_validate_warns_about_today_and_future_balance_dates(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            today = date.today()
            tomorrow = today.fromordinal(today.toordinal() + 1)
            config_path = root / "config.yml"
            config_path.write_text(
                "accounts:\n"
                "  - sure_account_id: 'sure-today'\n"
                "    bank_name: 'Example Bank'\n"
                "    account_id: 'today'\n"
                "    account_name: 'Today'\n"
                "    opening_balance:\n"
                "      amount: '100.00'\n"
                f"      date: '{today.isoformat()}'\n"
                "  - sure_account_id: 'sure-future'\n"
                "    bank_name: 'Example Bank'\n"
                "    account_id: 'future'\n"
                "    account_name: 'Future'\n"
                "    opening_balance:\n"
                "      amount: '100.00'\n"
                f"      date: '{tomorrow.isoformat()}'\n",
                encoding="utf-8",
            )
            data_path = root / "data"
            consume_path = root / "consume"
            data_path.mkdir()
            consume_path.mkdir()
            paths = {
                "config": config_path,
                "data": data_path,
                "consume": consume_path,
            }

            from core import account_config
            from core.clients.api_client import ApiClient

            with (
                patch.object(account_config, "CONFIG_PATH", str(config_path)),
                patch.dict(
                    os.environ,
                    {
                        "API_URL": "https://sure.example/api/v1/",
                        "API_KEY": "test-key",
                    },
                    clear=True,
                ),
                patch.object(
                    ApiClient,
                    "get_accounts",
                    return_value=[
                        {"id": "sure-today"},
                        {"id": "sure-future"},
                    ],
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                result = cli._validate_config(paths)

            self.assertEqual(result, 0)
            self.assertEqual(output.getvalue().count("today or in the future"), 2)
            self.assertIn("Configuration is valid.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
