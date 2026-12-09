import os
import tempfile
import unittest
from unittest.mock import patch

import yaml

from core import account_config
from core.models.transaction import Transaction
from worker.parsers.parser import Parser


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
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(
                {
                    "accounts": [{
                        "sure_account_id": "sure-123",
                        "bank_name": "Example Bank",
                        "account_id": "123456",
                        "account_name": "Checking",
                        "bank_id": "example-bank",
                        "csv_template": next(iter(templates)),
                    }],
                    "csv_templates": templates,
                },
                config_file,
                sort_keys=False,
            )

    def _template(self):
        return {
            "filename_pattern": "checking-*.csv",
            "delimiter": ",",
            "encoding": "utf-8-sig",
            "skip_rows": 1,
            "date_format": "%d/%m/%Y",
            "currency": "AUD",
            "columns": {
                "date": "Posted Date",
                "description": "Description",
                "id": "Reference",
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
                "Posted Date,Description,Amount,Reference\n"
                "01/06/2026,Coffee,-12.50,txn-1\n"
                "02/06/2026,Salary,1500.00,txn-2\n"
            )

        transactions = Parser().parse(path)

        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions[0]["bank_id"], "example-bank")
        self.assertEqual(transactions[0]["account_id"], "123456")
        self.assertEqual(transactions[0]["transaction_id"], "txn-1")
        self.assertEqual(str(transactions[0]["amount"]), "-12.50")
        self.assertEqual(transactions[0]["type"], "debit")
        self.assertEqual(transactions[0]["currency"], "AUD")
        self.assertEqual(transactions[1]["type"], "credit")

        transaction = Transaction.from_ofx_data(
            sure_account_id="sure-123",
            data=transactions[0],
        )
        self.assertEqual(transaction.nature, "expense")
        self.assertEqual(transaction.date, "2026-06-01")
        self.assertEqual(transaction.name, "Coffee")

    def test_csv_parser_supports_separate_debit_and_credit_columns(self):
        template = self._template()
        template["amount"] = {
            "debit_column": "Withdrawal",
            "credit_column": "Deposit",
        }
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Withdrawal,Deposit,Reference\n"
                "01/06/2026,Coffee,12.50,,txn-1\n"
                "02/06/2026,Salary,,1500.00,txn-2\n"
            )

        transactions = Parser().parse(path)

        self.assertEqual(str(transactions[0]["amount"]), "-12.50")
        self.assertEqual(transactions[0]["type"], "debit")
        self.assertEqual(str(transactions[1]["amount"]), "1500.00")
        self.assertEqual(transactions[1]["type"], "credit")

    def test_csv_parser_handles_localized_amounts_and_currency_columns(self):
        template = self._template()
        template.update({
            "delimiter": ";",
            "decimal_separator": ",",
            "thousands_separator": ".",
        })
        template["columns"]["currency"] = "Currency"
        template["amount"]["positive_is"] = "expense"
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "checking-europe.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date;Description;Amount;Reference;Currency\n"
                '01/06/2026;"Coffee, shop";"1.234,56";txn-1;eur\n'
            )

        transactions = Parser().parse(path)

        self.assertEqual(str(transactions[0]["amount"]), "1234.56")
        self.assertEqual(transactions[0]["type"], "debit")
        self.assertEqual(transactions[0]["currency"], "EUR")
        self.assertEqual(transactions[0]["description"], "Coffee, shop")

    def test_csv_parser_rejects_rows_with_both_debit_and_credit(self):
        template = self._template()
        template["amount"] = {
            "debit_column": "Withdrawal",
            "credit_column": "Deposit",
        }
        self._write_config({"checking": template})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Withdrawal,Deposit,Reference\n"
                "01/06/2026,Invalid,12.50,5.00,txn-1\n"
            )

        with self.assertRaisesRegex(ValueError, "both debit and credit amounts"):
            Parser().parse(path)

    def test_csv_parser_reports_invalid_dates(self):
        self._write_config({"checking": self._template()})
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(
                "Bank statement for June\n"
                "Posted Date,Description,Amount,Reference\n"
                "not-a-date,Coffee,-12.50,txn-1\n"
            )

        with self.assertRaisesRegex(ValueError, "invalid date"):
            Parser().parse(path)

    def test_csv_parser_rejects_files_matching_multiple_templates(self):
        template = self._template()
        second_template = dict(template)
        self._write_config({
            "checking": template,
            "other-checking": second_template,
        })
        path = os.path.join(self.temp_dir.name, "checking-june.csv")
        with open(path, "w", encoding="utf-8") as csv_file:
            csv_file.write("")

        with self.assertRaisesRegex(ValueError, "multiple CSV templates"):
            Parser().parse(path)


if __name__ == "__main__":
    unittest.main()
