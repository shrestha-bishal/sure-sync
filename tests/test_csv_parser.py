import json
import os
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import yaml

from core import account_config
from core.models.account import Account
from core.models.transaction import Transaction
from worker.parsers.csv_parser import csv_metadata_path
from worker.parsers.parser import Parser
from worker.processors.ofx_processor import OFXProcessor


class CsvParserTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.config_path = os.path.join(self.temp_dir.name, "config.yml")
        self.config_patch = patch.object(
            account_config,
            "CONFIG_PATH",
            self.config_path,
        )
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def _write_config(self, templates):
        template_names = list(templates)
        first_template = template_names[0] if template_names else None
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(
                {
                    "accounts": [
                        {
                            "sure_account_id": "sure-123",
                            "bank_name": "Example Bank",
                            "account_id": "123456",
                            "account_name": "Checking",
                            "bank_id": "example-bank",
                            "opening_balance": {
                                "amount": "100.00",
                                "date": "2026-01-01",
                            },
                            "csv_import": (
                                {
                                    "template": first_template,
                                    "filename_pattern": "checking-*.csv",
                                }
                                if first_template
                                else None
                            ),
                        },
                        {
                            "sure_account_id": "sure-456",
                            "bank_name": "Example Bank",
                            "account_id": "654321",
                            "account_name": "Savings",
                            "bank_id": "example-bank",
                            "opening_balance": {
                                "amount": "200.00",
                                "date": "2026-01-01",
                            },
                            "csv_import": None,
                        },
                    ],
                    "csv_templates": templates,
                },
                config_file,
                sort_keys=False,
            )

    def _template(self):
        return {
            "delimiter": ",",
            "encoding": "utf-8-sig",
            "skip_rows": 1,
            "date_format": "%d/%m/%Y",
            "currency": "AUD",
            "account": "example-bank:123456",
            "columns": {
                "date": "Posted Date",
                "description": "Description",
                "account": "Account Number",
            },
            "amount": {
                "column": "Amount",
                "positive_is": "income",
            },
        }

    def test_csv_rows_are_normalized_for_the_existing_processor(self):
        self._write_config({"checking": self._template()})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number\n"
                "01/06/2026,Coffee,-12.50,txn-1,123456\n"
                "02/06/2026,Salary,1500.00,txn-2,123456\n"
            )

        transactions = Parser().parse(path)

        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions[0]["bank_id"], "example-bank")
        self.assertEqual(transactions[0]["account_id"], "123456")
        self.assertEqual(str(transactions[0]["amount"]), "-12.50")
        self.assertEqual(transactions[0]["type"], "debit")
        self.assertEqual(transactions[0]["currency"], "AUD")
        self.assertEqual(transactions[1]["type"], "credit")
        self.assertEqual(transactions[1]["account_id"], "123456")

        transaction = Transaction.from_ofx_data(
            sure_account_id="sure-123",
            data=transactions[0],
        )
        self.assertEqual(transaction.nature, "expense")
        self.assertEqual(transaction.date, "2026-06-01")
        self.assertEqual(transaction.name, "Coffee")

    def test_csv_balance_uses_newest_transaction_date_in_either_row_order(self):
        template = self._template()
        template["columns"]["balance"] = "Balance"
        self._write_config({"checking": template})
        rows = [
            "01/06/2026,Coffee,-12.50,txn-1,123456,100.00\n",
            "03/06/2026,Salary,50.00,txn-2,123456,137.50\n",
            "02/06/2026,Tea,-2.00,txn-3,123456,102.00\n",
        ]

        for filename, ordered_rows in (
            ("checking-oldest-first.csv", rows),
            ("checking-newest-first.csv", list(reversed(rows))),
        ):
            path = os.path.join(self.temp_dir.name, filename)
            with open(path, "w", encoding="utf-8", newline="") as csv_file:
                csv_file.write(
                    "Bank statement\n"
                    "Posted Date,Description,Amount,Reference,Account Number,Balance\n"
                    + "".join(ordered_rows)
                )

            transactions = Parser().parse(path)
            balances = [
                transaction
                for transaction in transactions
                if "account_balance" in transaction
            ]

            self.assertEqual(len(balances), 1)
            self.assertEqual(balances[0]["account_balance"], Decimal("137.50"))
            self.assertEqual(
                balances[0]["balance_as_of"].isoformat(),
                "2026-06-03",
            )

    def test_invalid_optional_csv_balance_does_not_block_transactions(self):
        template = self._template()
        template["columns"]["balance"] = "Balance"
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement\n"
                "Posted Date,Description,Amount,Reference,Account Number,Balance\n"
                "01/06/2026,Coffee,-12.50,txn-1,123456,not-a-balance\n"
            )

        with patch("worker.parsers.csv_parser.logger.warning") as warning:
            transactions = Parser().parse(path)

        self.assertEqual(len(transactions), 1)
        self.assertNotIn("account_balance", transactions[0])
        warning.assert_called_once()

    def test_csv_without_account_column_uses_template_account(self):
        template = self._template()
        template["columns"]["account"] = None
        self._write_config({"checking": template})
        with open(self.config_path, "r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        config["accounts"][0]["csv_import"] = None
        config["accounts"][1]["csv_import"] = {
            "template": "checking",
            "filename_pattern": "checking-*.csv",
        }
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(config, config_file, sort_keys=False)
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference\n"
                "01/06/2026,Coffee,-12.50,txn-1\n"
            )

        transactions = Parser().parse(path)

        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0]["bank_id"], "example-bank")
        self.assertEqual(transactions[0]["account_id"], "654321")

    def test_account_csv_import_selects_template_and_account(self):
        template = self._template()
        template.pop("account", None)
        template.pop("filename_pattern", None)
        template["columns"]["account"] = None
        self._write_config({"checking": template})

        with open(self.config_path, "r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        config["accounts"][0]["csv_import"] = {
            "template": "checking",
            "filename_pattern": "checking-*.csv",
        }
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(config, config_file, sort_keys=False)

        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference\n"
                "01/06/2026,Coffee,-12.50,txn-1\n"
            )

        transactions = Parser().parse(path)

        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0]["bank_id"], "example-bank")
        self.assertEqual(transactions[0]["account_id"], "123456")

    def test_csv_import_without_filename_pattern_is_rejected(self):
        self._write_config({"checking": self._template()})
        with open(self.config_path, "r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        config["accounts"][0]["csv_import"]["filename_pattern"] = None
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(config, config_file, sort_keys=False)

        path = os.path.join(self.temp_dir.name, "statement.csv")
        with open(path, "w", encoding="utf-8") as csv_file:
            csv_file.write("")

        with self.assertRaisesRegex(ValueError, "invalid CSV filename_pattern"):
            Parser().parse(path)

    def test_csv_upload_metadata_uses_template_account(self):
        template = self._template()
        template["columns"]["account"] = None
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "uploaded-checking.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference\n"
                "01/06/2026,Coffee,-12.50,txn-1\n"
            )
        with open(csv_metadata_path(path), "w", encoding="utf-8") as metadata_file:
            json.dump({
                "csv_template": "checking",
            }, metadata_file)

        transactions = Parser().parse(path)

        self.assertEqual(transactions[0]["account_id"], "123456")

    def test_csv_rejects_account_identifier_that_does_not_match_template(self):
        self._write_config({"checking": self._template()})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number\n"
                "01/06/2026,Coffee,-12.50,txn-1,654321\n"
            )

        with self.assertRaisesRegex(ValueError, "does not match the configured account"):
            Parser().parse(path)

    def test_csv_parser_uses_template_currency_for_localized_amounts(self):
        template = self._template()
        template.update({
            "delimiter": ";",
            "decimal_separator": ",",
            "thousands_separator": ".",
            "currency": "eur",
        })
        template["amount"]["positive_is"] = "expense"
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "checking-europe.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date;Description;Amount;Reference;Account Number\n"
                '01/06/2026;"Coffee, shop";"1.234,56";txn-1;123456\n'
            )

        transactions = Parser().parse(path)

        self.assertEqual(str(transactions[0]["amount"]), "1234.56")
        self.assertEqual(transactions[0]["type"], "debit")
        self.assertEqual(transactions[0]["currency"], "EUR")
        self.assertEqual(transactions[0]["description"], "Coffee, shop")

    def test_csv_parser_requires_template_currency(self):
        template = self._template()
        del template["currency"]
        self._write_config({"checking": template})

        with self.assertRaisesRegex(ValueError, "requires a three-letter currency"):
            Parser().parse(os.path.join(self.temp_dir.name, "checking-june.csv"))

    def test_csv_parser_rejects_debit_and_credit_amount_configuration(self):
        template = self._template()
        template["amount"] = {
            "debit_column": "Withdrawal",
            "credit_column": "Deposit",
        }
        self._write_config({"checking": template})

        with self.assertRaisesRegex(ValueError, "amount.column"):
            Parser().parse(os.path.join(self.temp_dir.name, "checking-june.csv"))

    def test_csv_parser_reports_invalid_dates(self):
        self._write_config({"checking": self._template()})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number\n"
                "not-a-date,Coffee,-12.50,txn-1,123456\n"
            )

        with self.assertRaisesRegex(ValueError, "invalid date"):
            Parser().parse(path)

    def test_worker_processes_template_account_and_cleans_metadata(self):
        template = self._template()
        template["columns"]["balance"] = "Balance"
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "uploaded-checking.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number,Balance\n"
                "01/06/2026,Coffee,-12.50,txn-1,123456,987.50\n"
                "02/06/2026,Salary,1500.00,txn-2,123456,2487.50\n"
            )
        metadata_path = csv_metadata_path(path)
        with open(metadata_path, "w", encoding="utf-8") as metadata_file:
            json.dump({"csv_template": "checking"}, metadata_file)

        api_client = Mock()
        api_client.get_transactions_by_date.return_value = []
        api_client.create_transaction.return_value = SimpleNamespace(
            is_duplicate=False,
            is_successful=True,
            message="created",
        )
        api_client.find_unclaimed_transaction_id.return_value = None
        stored_transactions = []

        def store_transaction(**values):
            transaction = SimpleNamespace(
                id=len(stored_transactions) + 1,
                delivery_mode=values["delivery_mode"],
                delivery_status="pending",
                date=values["date"],
                amount=values["amount"],
                description=values["description"],
            )
            stored_transactions.append(transaction)
            return transaction, True

        archive_path = os.path.join(self.temp_dir.name, "processed.csv")
        processor = OFXProcessor(
            parser=Parser(),
            api_client=api_client,
            valid_mappings={
                account.account_ref: account
                for account in account_config.load_accounts()
            },
            stats=Mock(),
        )

        with (
            patch("worker.processors.ofx_processor.move", side_effect=os.replace),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value=archive_path,
            ) as archive,
            patch(
                "worker.processors.ofx_processor.store_imported_transaction",
                side_effect=store_transaction,
            ),
            patch(
                "worker.processors.ofx_processor.get_claimed_external_ids",
                return_value=set(),
            ),
            patch(
                "worker.processors.ofx_processor.save_bank_balance"
            ) as save_balance,
            patch("worker.processors.ofx_processor.update_delivery_result") as update,
            patch("worker.processors.ofx_processor.upsert_account_sync"),
            patch("worker.processors.ofx_processor.log"),
        ):
            processor.process(path)

        self.assertEqual(api_client.create_transaction.call_count, 2)
        created_account_ids = {
            call.kwargs["transaction"].account_id
            for call in api_client.create_transaction.call_args_list
        }
        self.assertEqual(created_account_ids, {"sure-123"})
        self.assertEqual(update.call_count, 2)
        save_balance.assert_called_once_with(
            "example-bank:123456",
            Decimal("2487.50"),
            date(2026, 6, 2),
        )
        self.assertEqual(
            archive.call_args.args[4].strftime("%d%b%Y"),
            "01Jun2026",
        )
        self.assertEqual(
            archive.call_args.args[5].strftime("%d%b%Y"),
            "02Jun2026",
        )
        api_client.get_accounts.assert_not_called()
        api_client.get_transactions_by_date.assert_called_once()
        self.assertTrue(os.path.isfile(archive_path))
        self.assertFalse(os.path.exists(metadata_path))

    def test_worker_claims_existing_sure_match_once_for_repeated_rows(self):
        self._write_config({"checking": self._template()})
        path = os.path.join(self.temp_dir.name, "uploaded-checking.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number\n"
                "01/06/2026,Coffee,-12.50,txn-1,123456\n"
                "01/06/2026,Coffee,-12.50,txn-2,123456\n"
                "01/06/2026,Coffee,-12.50,txn-3,123456\n"
            )
        with open(csv_metadata_path(path), "w", encoding="utf-8") as metadata_file:
            json.dump({"csv_template": "checking"}, metadata_file)

        api_client = Mock()
        api_client.get_transactions_by_date.return_value = [{
            "id": "sure-coffee-1",
            "account_id": "sure-123",
            "date": "2026-06-01",
            "amount": "12.50",
            "name": "Coffee",
            "currency": "AUD",
        }]
        api_client.create_transaction.return_value = SimpleNamespace(
            is_duplicate=False,
            is_successful=True,
            message="created",
            external_id="sure-created-id",
        )
        from core.clients.transactions_client import TransactionsClient

        api_client.find_unclaimed_transaction_id.side_effect = (
            TransactionsClient.find_unclaimed_match_id
        )

        stored_transactions = []

        def store_transaction(**values):
            transaction = SimpleNamespace(
                id=len(stored_transactions) + 1,
                delivery_mode=values["delivery_mode"],
                delivery_status="pending",
                date=values["date"],
                amount=values["amount"],
                description=values["description"],
            )
            stored_transactions.append(transaction)
            return transaction, True

        archive_path = os.path.join(self.temp_dir.name, "processed.csv")
        processor = OFXProcessor(
            parser=Parser(),
            api_client=api_client,
            valid_mappings={
                account.account_ref: account
                for account in account_config.load_accounts()
            },
            stats=Mock(),
        )
        with (
            patch("worker.processors.ofx_processor.move", side_effect=os.replace),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value=archive_path,
            ),
            patch(
                "worker.processors.ofx_processor.store_imported_transaction",
                side_effect=store_transaction,
            ),
            patch(
                "worker.processors.ofx_processor.get_claimed_external_ids",
                return_value=set(),
            ),
            patch(
                "worker.processors.ofx_processor.update_delivery_result"
            ) as update,
            patch("worker.processors.ofx_processor.upsert_account_sync"),
            patch("worker.processors.ofx_processor.log"),
        ):
            processor.process(path)

        self.assertEqual(api_client.get_transactions_by_date.call_count, 1)
        self.assertEqual(api_client.create_transaction.call_count, 2)
        self.assertEqual(
            [call.args[1] for call in update.call_args_list],
            ["duplicate", "sent", "sent"],
        )
        self.assertEqual(
            update.call_args_list[0].kwargs["external_id"],
            "sure-coffee-1",
        )
        created_transactions = [
            call.kwargs["transaction"]
            for call in api_client.create_transaction.call_args_list
        ]
        self.assertTrue(
            all(transaction.external_id and transaction.source == "sure-sync"
                for transaction in created_transactions)
        )

    def test_worker_persists_simplefin_accounts_without_pushing(self):
        template = self._template()
        template["columns"]["balance"] = "Balance"
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "uploaded-checking.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference,Account Number,Balance\n"
                "01/06/2026,Coffee,-12.50,txn-1,123456,987.50\n"
            )
        with open(csv_metadata_path(path), "w", encoding="utf-8") as metadata_file:
            json.dump({"csv_template": "checking"}, metadata_file)
        mapping = account_config.load_accounts()[0].model_copy(
            update={
                "delivery_mode": "simplefin",
                "sure_account_id": None,
            }
        )
        archive_path = os.path.join(self.temp_dir.name, "processed.csv")
        api_client = Mock()
        processor = OFXProcessor(
            parser=Parser(),
            api_client=api_client,
            valid_mappings={mapping.account_ref: mapping},
            stats=Mock(),
        )

        store = Mock(return_value=(
            SimpleNamespace(
                id=1,
                delivery_mode="simplefin",
                delivery_status=None,
                date="2026-06-01",
                amount="-12.50",
                description="Coffee",
            ),
            True,
        ))
        with (
            patch("worker.processors.ofx_processor.move", side_effect=os.replace),
            patch(
                "worker.processors.ofx_processor.archive_file",
                return_value=archive_path,
            ),
            patch(
                "worker.processors.ofx_processor.store_imported_transaction",
                store,
            ),
            patch(
                "worker.processors.ofx_processor.save_bank_balance"
            ) as save_balance,
            patch("worker.processors.ofx_processor.upsert_account_sync"),
            patch("worker.processors.ofx_processor.log"),
        ):
            processor.process(path)

        api_client.create_transaction.assert_not_called()
        api_client.get_transactions_by_date.assert_not_called()
        store.assert_called_once()
        save_balance.assert_called_once_with(
            "example-bank:123456",
            Decimal("987.50"),
            date(2026, 6, 1),
        )
        self.assertTrue(os.path.isfile(archive_path))

    def test_simplefin_mapping_does_not_require_sure_account_id(self):
        account = Account(
            bank_name="Example Bank",
            account_id="123456",
            account_name="Checking",
            delivery_mode="simplefin",
            opening_balance={"amount": "100.00", "date": "2026-01-01"},
        )

        account_config.save_accounts([account])

        saved = account_config.load_accounts()[0]
        self.assertEqual(saved.delivery_mode, "simplefin")
        self.assertIsNone(saved.sure_account_id)

    def test_push_mapping_still_requires_sure_account_id(self):
        with self.assertRaisesRegex(ValueError, "requires sure_account_id"):
            Account(
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )

    def test_csv_parser_rejects_files_matching_multiple_templates(self):
        template = self._template()
        second_template = dict(template)
        self._write_config({
            "checking": template,
            "other-checking": second_template,
        })
        with open(self.config_path, "r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        config["accounts"][1]["csv_import"] = {
            "template": "other-checking",
            "filename_pattern": "checking-*.csv",
        }
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(config, config_file, sort_keys=False)
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8") as csv_file:
            csv_file.write("")

        with self.assertRaisesRegex(ValueError, "multiple CSV templates"):
            Parser().parse(path)


if __name__ == "__main__":
    unittest.main()
