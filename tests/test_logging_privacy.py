import os
import unittest
from io import StringIO
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.clients.transactions_client import TransactionsClient
from core.helpers.live_dashboard import LiveWorkerDashboard
from core.models.creation_result import CreationResult
from core.helpers.logger import (
    mask_account_ref,
    mask_identifier,
    redact_secrets,
)
from core.models.account import Account
from core.models.transaction import Transaction
from worker.processors.ofx_processor import OFXProcessor
from rich.console import Console


class LoggingPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.transaction = Transaction(
            account_id="sure-account-987654",
            date="2026-12-07",
            amount=84.12,
            name="Sensitive Merchant",
            currency="AUD",
            nature="expense",
        )
        self.base = Mock()
        self.base.post.return_value = {
            "transaction": {"notes": "Sensitive API response"}
        }
        self.client = TransactionsClient(self.base)

    def test_api_key_is_scrubbed_from_logs_and_exception_text(self):
        api_key = "super-secret-api-key"
        with patch.dict(
            "os.environ",
            {"API_KEY": api_key, "WEB_PASSWORD": "dashboard-secret"},
            clear=False,
        ):
            self.assertEqual(
                redact_secrets(
                    f"Request failed for API_KEY={api_key}"
                ),
                "Request failed for API_KEY=[REDACTED]",
            )
            self.assertNotIn(
                api_key,
                redact_secrets(
                    RuntimeError(
                        f"Unexpected HTTP traceback with key {api_key}"
                    )
                ),
            )
            from urllib.parse import quote

            self.assertNotIn(
                quote(api_key),
                redact_secrets(f"Authorization failed: {quote(api_key)}"),
            )
            self.assertNotIn(
                "dashboard-secret",
                redact_secrets("Web config contained dashboard-secret"),
            )

    def test_source_reference_masks_both_ids_and_null_bank_id(self):
        self.assertEqual(
            mask_account_ref("bank-123456", "source-987654"),
            "xxx3456:xxx7654",
        )
        self.assertEqual(
            mask_account_ref(None, "source-987654"),
            ":xxx7654",
        )
        self.assertEqual(mask_identifier("42"), "xxx")

    def test_transaction_details_are_omitted_by_default(self):
        with (
            patch(
                "core.clients.transactions_client.LOG_TRANSACTION_DETAILS",
                False,
            ),
            patch("core.clients.transactions_client.log") as log_mock,
        ):
            self.client.create(self.transaction)

        output = " ".join(call.args[0] for call in log_mock.call_args_list)
        self.assertIn("[CREATE] Creating transaction", output)
        self.assertIn("Transaction created", output)
        self.assertNotIn("sure-account-987654", output)
        self.assertNotIn("Sensitive Merchant", output)
        self.assertNotIn("84.12", output)
        self.assertNotIn("Sensitive API response", output)

    def test_opted_in_transaction_details_still_mask_account_id(self):
        with (
            patch(
                "core.clients.transactions_client.LOG_TRANSACTION_DETAILS",
                True,
            ),
            patch("core.clients.transactions_client.log") as log_mock,
        ):
            self.client.create(self.transaction)

        output = " ".join(call.args[0] for call in log_mock.call_args_list)
        self.assertIn("xxx7654", output)
        self.assertIn("Sensitive Merchant", output)
        self.assertIn("84.12 AUD", output)
        self.assertNotIn("sure-account-987654", output)
        self.assertNotIn("Sensitive API response", output)

    def test_created_transaction_id_is_returned_for_persistence(self):
        self.base.post.return_value = {"transaction": {"id": 314}}
        with (
            patch("core.clients.transactions_client.log"),
        ):
            result = self.client.create(self.transaction)

        self.assertEqual(result.external_id, "314")

    def test_unmapped_source_reference_is_masked_in_worker_logs(self):
        parser = Mock()
        parser.parse.return_value = [
            {
                "bank_id": "bank-123456",
                "account_id": "source-987654",
                "date": "2026-12-07",
            }
        ]
        stats = Mock()
        processor = OFXProcessor(
            parser=parser,
            api_client=Mock(),
            valid_mappings={},
            stats=stats,
        )

        with (
            patch("worker.processors.ofx_processor.log") as log_mock,
            patch("worker.processors.ofx_processor.move"),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value="failed.ofx",
            ),
        ):
            processor.process("statement.ofx")

        output = " ".join(call.args[0] for call in log_mock.call_args_list)
        self.assertIn("xxx3456:xxx7654", output)
        self.assertNotIn("bank-123456", output)
        self.assertNotIn("source-987654", output)
        failure = stats.on_failure.call_args.args[1]
        self.assertIn("xxx3456:xxx7654", str(failure))

    def test_worker_reuses_startup_mappings_for_each_file(self):
        parser = Mock()
        parser.parse.side_effect = ValueError("invalid test file")
        api_client = Mock()
        processor = OFXProcessor(
            parser=parser,
            api_client=api_client,
            valid_mappings={},
            stats=Mock(),
        )

        with (
            patch("worker.processors.ofx_processor.log"),
            patch("worker.processors.ofx_processor.move"),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value="failed.ofx",
            ),
        ):
            processor.process("first.ofx")
            processor.process("second.ofx")

        api_client.get_accounts.assert_not_called()

    def test_invalid_mapping_logs_mask_source_and_sure_ids(self):
        account = Account(
            sure_account_id="sure-account-111222",
            bank_name="Example Bank",
            account_id="source-987654",
            account_name="Everyday",
            bank_id="bank-123456",
            opening_balance={"amount": "100.00", "date": "2026-01-01"},
        )
        processor = OFXProcessor(
            parser=Mock(),
            api_client=Mock(),
            valid_mappings={},
            stats=Mock(),
        )
        processor.api_client.get_accounts.return_value = []

        with (
            patch(
                "worker.processors.ofx_processor.get_accounts",
                return_value=[account],
            ),
            patch("worker.processors.ofx_processor.log") as log_mock,
        ):
            processor._load_valid_mappings()

        output = " ".join(call.args[0] for call in log_mock.call_args_list)
        self.assertIn("xxx3456:xxx7654", output)
        self.assertIn("xxx1222", output)
        self.assertNotIn("bank-123456", output)
        self.assertNotIn("source-987654", output)
        self.assertNotIn("sure-account-111222", output)

    def test_worker_prints_aligned_transaction_table_when_enabled(self):
        account = Account(
            sure_account_id="sure-account-987654",
            bank_name="Example Bank",
            account_id="source-987654",
            account_name="Everyday",
            bank_id="bank-123456",
            opening_balance={"amount": "100.00", "date": "2026-01-01"},
        )
        parser = Mock()
        parser.parse.return_value = [
            {
                "bank_id": "bank-123456",
                "account_id": "source-987654",
                "date": "2026-01-05",
                "amount": 125.4,
                "description": "Grocery Market",
                "currency": "AUD",
                "type": "debit",
            },
            {
                "bank_id": "bank-123456",
                "account_id": "source-987654",
                "date": "2026-01-08",
                "amount": 2500.0,
                "description": "Example Payroll",
                "currency": "AUD",
                "type": "credit",
            },
        ]
        api_client = Mock()
        api_client.get_transactions_by_date.return_value = []
        api_client.find_unclaimed_transaction_id.return_value = None
        api_client.create_transaction.side_effect = [
            CreationResult(True, False),
            CreationResult(True, True),
        ]
        processor = OFXProcessor(
            parser=parser,
            api_client=api_client,
            valid_mappings={"bank-123456:source-987654": account},
            stats=Mock(),
            show_transactions=True,
        )

        with (
            patch(
                "worker.processors.ofx_processor.store_imported_transaction",
                side_effect=lambda **values: (
                    SimpleNamespace(
                        id=1,
                        delivery_mode=values["delivery_mode"],
                        delivery_status="pending",
                        date=values["date"],
                        amount=values["amount"],
                        description=values["description"],
                    ),
                    True,
                ),
            ),
            patch(
                "worker.processors.ofx_processor.get_claimed_external_ids",
                return_value=set(),
            ),
            patch("worker.processors.ofx_processor.update_delivery_result"),
            patch("worker.processors.ofx_processor.upsert_account_sync"),
            patch("worker.processors.ofx_processor.move"),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value="processed.ofx",
            ),
            patch("worker.processors.ofx_processor.log") as log_mock,
            patch("core.helpers.logger.log") as table_log_mock,
        ):
            processor.process("statement.ofx")

        output = [
            call.args[0]
            for call in (*log_mock.call_args_list, *table_log_mock.call_args_list)
        ]
        header = next(line for line in output if line.startswith("Date"))
        first_row = next(line for line in output if "Grocery Market" in line)
        second_row = next(line for line in output if "Example Payroll" in line)
        self.assertEqual(header.index("Amount"), first_row.index("125.40 AUD"))
        self.assertEqual(header.index("Amount"), second_row.index("2,500.00 AUD"))
        self.assertIn("Created", first_row)
        self.assertIn("Duplicate", second_row)

    def test_live_account_panel_masks_account_identifiers(self):
        output = StringIO()
        console = Console(file=output, width=120, record=True)
        dashboard = LiveWorkerDashboard(
            account_rows=[{
                "account_ref": "bank-123456:source-987654",
                "account": "Everyday",
                "source": "Example Bank xxx7654",
                "sure_account": "xxx7654",
                "latest_transaction": "2026-01-08",
                "last_activity": "Never",
                "mapping": "Valid",
            }],
            valid_count=1,
            total_count=1,
            console=console,
        )
        dashboard("2026-12-08T08:43:15 | Watching for OFX files")
        console.print(dashboard._render())

        rendered = console.export_text()
        self.assertIn("Everyday", rendered)
        self.assertIn("Watching for OFX files", rendered)
        self.assertIn("xxx7654", rendered)
        self.assertNotIn("source-987654", rendered)

    def test_dry_run_checks_duplicates_without_mutating_local_or_remote_state(self):
        account = Account(
            sure_account_id="sure-account-987654",
            bank_name="Example Bank",
            account_id="source-987654",
            account_name="Everyday",
            bank_id="bank-123456",
            opening_balance={"amount": "100.00", "date": "2026-01-01"},
        )
        parser = Mock()
        parser.parse.return_value = [
            {
                "bank_id": "bank-123456",
                "account_id": "source-987654",
                "date": "2026-01-05",
                "amount": 125.4,
                "description": "Grocery Market",
                "currency": "AUD",
                "type": "debit",
            },
            {
                "bank_id": "bank-123456",
                "account_id": "source-987654",
                "date": "2026-01-08",
                "amount": 2500.0,
                "description": "Example Payroll",
                "currency": "AUD",
                "type": "credit",
            },
        ]
        api_client = Mock()
        api_client.get_transactions_by_date.return_value = [{
            "id": "existing-payroll",
            "account_id": "sure-account-987654",
            "date": "2026-01-08",
            "amount": "-2500",
            "name": "Example Payroll",
            "currency": "AUD",
        }]
        from core.clients.transactions_client import TransactionsClient

        api_client.find_unclaimed_transaction_id.side_effect = (
            TransactionsClient.find_unclaimed_match_id
        )
        processor = OFXProcessor(
            parser=parser,
            api_client=api_client,
            valid_mappings={"bank-123456:source-987654": account},
            stats=Mock(),
            dry_run=True,
        )

        with (
            patch(
                "worker.processors.ofx_processor.store_imported_transaction"
            ) as store,
            patch("worker.processors.ofx_processor.update_delivery_result") as update,
            patch("worker.processors.ofx_processor.upsert_account_sync") as sync,
            patch("worker.processors.ofx_processor.move") as move_file,
            patch("worker.processors.ofx_processor.archive_file") as archive,
            patch("worker.processors.ofx_processor.log"),
            patch("worker.processors.ofx_processor.log_table") as table,
        ):
            processor.process("statement.ofx")

        self.assertEqual(api_client.get_transactions_by_date.call_count, 1)
        api_client.create_transaction.assert_not_called()
        store.assert_not_called()
        update.assert_not_called()
        sync.assert_not_called()
        move_file.assert_not_called()
        archive.assert_not_called()
        processor.stats.on_success.assert_not_called()
        processor.stats.on_failure.assert_not_called()
        self.assertEqual(
            [row[-1] for row in table.call_args.args[2]],
            ["Would create", "Duplicate"],
        )

    def test_worker_dry_run_skips_database_and_stats_initialization(self):
        from worker import main

        with tempfile.TemporaryDirectory() as temporary_directory:
            with (
                patch.object(main, "CONSUME_PATH", temporary_directory),
                patch.object(main, "API_URL", "https://sure.example/api/v1/"),
                patch.object(main, "API_KEY", "test-key"),
                patch.object(main, "Parser"),
                patch.object(main, "ApiClient") as api_client_class,
                patch.object(main, "get_accounts", return_value=[]),
                patch.object(main, "TransactionFileHandler") as handler_class,
                patch.object(main, "init_db") as init_db,
                patch.object(main.AppStats, "load") as load_stats,
                patch.object(main, "log"),
            ):
                api_client_class.return_value.get_accounts.return_value = []

                main._run_worker(
                    watch=False,
                    show_transactions=False,
                    show_accounts=False,
                    dry_run=True,
                    dashboard=None,
                )

        init_db.assert_not_called()
        load_stats.assert_not_called()

    def test_simplefin_only_worker_does_not_require_sure_api_credentials(self):
        from worker import main

        account = Account(
            bank_name="Example Bank",
            account_id="source-987654",
            account_name="Everyday",
            delivery_mode="simplefin",
            opening_balance={"amount": "100.00", "date": "2026-01-01"},
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            consume_directory = os.path.join(temporary_directory, "consume")
            with (
                patch.object(main, "CONSUME_PATH", consume_directory),
                patch.object(
                    main,
                    "PROCESSED_DIR",
                    os.path.join(consume_directory, "processed"),
                ),
                patch.object(
                    main,
                    "FAILED_DIR",
                    os.path.join(consume_directory, "failed"),
                ),
                patch.object(main, "DATA_PATH", temporary_directory),
                patch.object(main, "API_URL", None),
                patch.object(main, "API_KEY", None),
                patch.object(main, "Parser"),
                patch.object(main, "ApiClient") as api_client_class,
                patch.object(main, "get_accounts", return_value=[account]),
                patch.object(main, "init_db"),
                patch.object(main.AppStats, "load", return_value=Mock()),
                patch.object(main, "TransactionFileHandler") as handler_class,
                patch.object(main, "log"),
            ):
                main._run_worker(
                    watch=False,
                    show_transactions=False,
                    show_accounts=False,
                    dry_run=False,
                    dashboard=None,
                )

        api_client_class.assert_not_called()
        handler_class.return_value.process_existing_files.assert_called_once_with(
            consume_directory
        )


if __name__ == "__main__":
    unittest.main()
