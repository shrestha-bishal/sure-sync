import asyncio
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from core import account_config
from core.models.account import Account
from web.routes import api as web_api
from worker.handlers.transaction_file_handler import TransactionFileHandler
from worker.parsers.csv_parser import CsvParser, csv_metadata_path


def _request_with_body(body, headers=()):
    messages = [{
        "type": "http.request",
        "body": body,
        "more_body": False,
    }]

    async def receive():
        return messages.pop(0)

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/uploads",
            "raw_path": b"/api/uploads",
            "query_string": b"",
            "headers": list(headers),
            "server": ("testserver", 80),
            "client": ("testclient", 123),
        },
        receive,
    )


class WebUploadTests(unittest.TestCase):
    def test_upload_saves_ofx_to_consume_folder_without_using_client_path(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"OFX contents")
            with patch.object(web_api, "CONSUME_PATH", consume_dir):
                result = asyncio.run(
                    web_api.upload_file(request, filename="../../statement.ofx")
                )

            filenames = os.listdir(consume_dir)
            self.assertEqual(len(filenames), 1)
            self.assertTrue(filenames[0].endswith("-statement.ofx"))
            self.assertFalse(filenames[0].startswith("."))
            self.assertEqual(result, {
                "filename": "statement.ofx",
                "status": "uploaded",
            })
            with open(os.path.join(consume_dir, filenames[0]), "rb") as uploaded:
                self.assertEqual(uploaded.read(), b"OFX contents")

    def test_upload_accepts_qfx_files(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"QFX contents")
            with patch.object(web_api, "CONSUME_PATH", consume_dir):
                result = asyncio.run(
                    web_api.upload_file(request, filename="statement.qfx")
                )

            filenames = os.listdir(consume_dir)
            self.assertEqual(len(filenames), 1)
            self.assertTrue(filenames[0].endswith("-statement.qfx"))
            self.assertEqual(result, {
                "filename": "statement.qfx",
                "status": "uploaded",
            })

    def test_upload_rejects_unsupported_extensions(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"PDF contents")
            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                self.assertRaises(HTTPException) as error,
            ):
                asyncio.run(web_api.upload_file(request, filename="statement.pdf"))

            self.assertEqual(error.exception.status_code, 415)
            self.assertEqual(os.listdir(consume_dir), [])

    def test_csv_upload_requires_a_template(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"CSV contents")
            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                self.assertRaises(HTTPException) as error,
            ):
                asyncio.run(
                    web_api.upload_file(request, filename="checking.csv")
                )

            self.assertEqual(error.exception.status_code, 422)
            self.assertEqual(os.listdir(consume_dir), [])

    def test_saving_csv_template_requires_currency(self):
        template = {
            "columns": {
                "date": "Date",
                "description": "Description",
            },
            "amount": {
                "column": "Amount",
                "positive_is": "income",
            },
        }

        with self.assertRaises(HTTPException) as error:
            asyncio.run(web_api.save_csv_template({
                "name": "checking",
                "template": template,
            }))

        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("requires a three-letter currency", error.exception.detail)

    def test_saving_csv_template_requires_opening_balance_choice(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
            )
            template = {
                "account": account.account_ref,
                "filename_pattern": "checking-*.csv",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(web_api.save_csv_template({
                        "name": "checking",
                        "template": template,
                    }))

            self.assertEqual(error.exception.status_code, 400)
            self.assertEqual(
                error.exception.detail,
                "Enter a balance and date, or tick No opening balance",
            )

    def test_csv_template_save_rejects_today_and_future_balance_dates(self):
        for opening_date in (
            date.today(),
            date.today() + timedelta(days=1),
        ):
            with self.subTest(opening_date=opening_date):
                with tempfile.TemporaryDirectory() as root:
                    config_path = os.path.join(root, "config.yml")
                    account = Account(
                        sure_account_id="sure-123",
                        bank_name="Example Bank",
                        account_id="123456",
                        account_name="Checking",
                        opening_balance="none",
                    )
                    template = {
                        "account": account.account_ref,
                        "filename_pattern": "checking-*.csv",
                        "currency": "AUD",
                        "columns": {
                            "date": "Date",
                            "description": "Description",
                        },
                        "amount": {
                            "column": "Amount",
                            "positive_is": "income",
                        },
                    }
                    with patch.object(account_config, "CONFIG_PATH", config_path):
                        account_config.save_accounts([account])
                        with self.assertRaises(HTTPException) as error:
                            asyncio.run(web_api.save_csv_template({
                                "name": "checking",
                                "template": template,
                                "opening_balance": {
                                    "amount": "100.00",
                                    "date": opening_date,
                                },
                            }))

                self.assertEqual(error.exception.status_code, 400)
                self.assertIn("before today", error.exception.detail)

    def test_csv_preview_and_upload_use_reusable_template_account_mapping(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                csv_import={
                    "template": "example-bank",
                    "filename_pattern": "checking-*.csv",
                },
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            template = {
                "account": account.account_ref,
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": "Account",
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }
            csv_body = (
                b"Date,Description,Amount,Account\n"
                b"2026-06-01,Coffee,-12.50,123456\n"
            )
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                saved_template = asyncio.run(
                    web_api.save_csv_template({
                        "name": "example-bank",
                        "template": template,
                        "opening_balance": {
                            "amount": "100.00",
                            "date": "2026-01-01",
                        },
                    })
                )
                self.assertEqual(saved_template["name"], "example-bank")

                preview = asyncio.run(
                    web_api.preview_csv(
                        _request_with_body(csv_body),
                        filename="checking-june.csv",
                        encoding="utf-8-sig",
                        delimiter="",
                        skip_rows=0,
                        account_column="Account",
                    )
                )
                self.assertEqual(preview["account_values"], ["123456"])
                self.assertEqual(preview["sample_row_numbers"], [2])

                with patch.object(web_api, "CONSUME_PATH", root):
                    result = asyncio.run(
                        web_api.upload_file(
                            _request_with_body(csv_body),
                            filename="checking-june.csv",
                            csv_template="example-bank",
                        )
                    )

            self.assertEqual(result["csv_template"], "example-bank")
            csv_paths = [
                os.path.join(root, name)
                for name in os.listdir(root)
                if name.endswith(".csv")
            ]
            self.assertEqual(len(csv_paths), 1)
            self.assertTrue(os.path.isfile(csv_metadata_path(csv_paths[0])))
            with patch.object(account_config, "CONFIG_PATH", config_path):
                parsed = CsvParser().parse(csv_paths[0])
            self.assertEqual(parsed[0]["account_id"], "123456")
            self.assertTrue(os.path.exists(csv_paths[0]))

    def test_csv_validation_reports_row_errors_without_saving_template(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            template = {
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": None,
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
                "account": account.account_ref,
            }
            csv_body = (
                b"Date,Description,Amount\n"
                b"bad-date,Coffee,-12.50\n"
                b"2026-06-02,Groceries,invalid\n"
            )
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                result = asyncio.run(
                    web_api.validate_csv_import(
                        _request_with_body(csv_body),
                        filename="checking.csv",
                        template_name="checking",
                        selected_account_ref=account.account_ref,
                        template=json.dumps(template),
                    )
                )

                saved_account = account_config.load_accounts()[0]
                saved_templates = account_config.load_csv_templates()

            self.assertEqual(result["error_count"], 2)
            self.assertEqual(result["errors"][0]["row"], 2)
            self.assertEqual(result["errors"][0]["column"], "Date")
            self.assertIn("invalid date", result["errors"][0]["message"])
            self.assertEqual(
                result["errors"][0]["values"],
                ["bad-date", "Coffee", "-12.50"],
            )
            self.assertEqual(result["errors"][1]["row"], 3)
            self.assertIn("invalid amount", result["errors"][1]["message"])
            self.assertIsNone(saved_account.csv_import)
            self.assertEqual(saved_templates, {})

    def test_csv_validation_rejects_duplicate_filename_patterns(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            configured_account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                csv_import={
                    "template": "checking",
                    "filename_pattern": "checking-*.csv",
                },
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            selected_account = Account(
                sure_account_id="sure-456",
                bank_name="Example Bank",
                account_id="654321",
                account_name="Savings",
                bank_id="example-bank",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([
                    configured_account,
                    selected_account,
                ])
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(
                        web_api.validate_csv_import(
                            _request_with_body(b""),
                            filename="savings.csv",
                            template_name="savings",
                            selected_account_ref=selected_account.account_ref,
                            template=json.dumps({
                                "account": selected_account.account_ref,
                                "filename_pattern": "CHECKING-*.CSV",
                            }),
                        )
                    )

            self.assertEqual(error.exception.status_code, 422)
            self.assertIn("already assigned", error.exception.detail)

    def test_account_identifier_is_checked_after_account_selection(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            template = {
                "account": "",
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": "Account",
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }
            csv_body = (
                b"Date,Description,Amount,Account\n"
                b"2026-06-01,Coffee,-12.50,999999\n"
            )
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                clean_result = asyncio.run(
                    web_api.validate_csv_import(
                        _request_with_body(csv_body),
                        filename="checking.csv",
                        template_name="checking",
                        selected_account_ref="",
                        template=json.dumps(template),
                    )
                )

                template["account"] = account.account_ref
                account_result = asyncio.run(
                    web_api.validate_csv_import(
                        _request_with_body(csv_body),
                        filename="checking.csv",
                        template_name="checking",
                        selected_account_ref=account.account_ref,
                        template=json.dumps(template),
                    )
                )

            self.assertEqual(clean_result["error_count"], 0)
            self.assertEqual(account_result["error_count"], 1)
            self.assertEqual(account_result["errors"][0]["row"], 2)
            self.assertEqual(account_result["errors"][0]["column"], "Account")
            self.assertIn(
                "does not match",
                account_result["errors"][0]["message"],
            )

    def test_saving_template_updates_selected_account_mapping(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            template = {
                "account": account.account_ref,
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": None,
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                result = asyncio.run(
                    web_api.save_csv_template({
                        "name": "checking",
                        "template": template,
                        "opening_balance": "none",
                    })
                )

                saved_account = account_config.load_accounts()[0]
                saved_templates = account_config.load_csv_templates()

            self.assertEqual(saved_account.sure_account_id, "sure-123")
            self.assertEqual(saved_account.csv_import.template, "checking")
            self.assertEqual(
                saved_account.csv_import.filename_pattern,
                "checking-*.csv",
            )
            self.assertEqual(saved_account.opening_balance, "none")
            self.assertEqual(saved_templates["checking"], result["template"])
            self.assertEqual(result["template"]["account"], account.account_ref)
            self.assertNotIn("filename_pattern", saved_templates["checking"])

    def test_account_save_persists_csv_template_and_account_together(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = {
                "sure_account_id": "sure-123",
                "bank_name": "Example Bank",
                "account_id": "123456",
                "account_name": "Checking",
                "bank_id": "example-bank",
                "opening_balance": {
                    "amount": "100.00",
                    "date": "2026-01-01",
                },
                "csv_import": {
                    "template": "checking",
                    "filename_pattern": "checking-*.csv",
                },
            }
            template = {
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "decimal_separator": ".",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": None,
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }

            with patch.object(account_config, "CONFIG_PATH", config_path):
                result = asyncio.run(
                    web_api.save_account_with_csv_import({
                        "account": account,
                        "previous_account_ref": None,
                        "template": template,
                    })
                )
                saved_account = account_config.load_accounts()[0]
                saved_templates = account_config.load_csv_templates()

            self.assertTrue(result["success"])
            self.assertEqual(saved_account.csv_import.template, "checking")
            self.assertEqual(
                saved_account.csv_import.filename_pattern,
                "checking-*.csv",
            )
            self.assertEqual(saved_templates["checking"]["columns"]["date"], "Date")
            self.assertNotIn(
                "filename_pattern",
                saved_templates["checking"],
            )
            self.assertEqual(
                saved_templates["checking"]["account"],
                saved_account.account_ref,
            )

    def test_csv_upload_without_account_column_uses_template_account(self):
        with tempfile.TemporaryDirectory() as root:
            config_path = os.path.join(root, "config.yml")
            account = Account(
                sure_account_id="sure-123",
                bank_name="Example Bank",
                account_id="123456",
                account_name="Checking",
                bank_id="example-bank",
                csv_import={
                    "template": "single-account",
                    "filename_pattern": "checking-*.csv",
                },
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            template = {
                "account": account.account_ref,
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
                "encoding": "utf-8-sig",
                "skip_rows": 0,
                "date_format": "%Y-%m-%d",
                "currency": "AUD",
                "columns": {
                    "date": "Date",
                    "description": "Description",
                    "account": None,
                },
                "amount": {
                    "column": "Amount",
                    "positive_is": "income",
                },
            }
            csv_body = (
                b"Date,Description,Amount\n"
                b"2026-06-01,Coffee,-12.50\n"
            )
            with patch.object(account_config, "CONFIG_PATH", config_path):
                account_config.save_accounts([account])
                saved_template = asyncio.run(
                    web_api.save_csv_template({
                        "name": "single-account",
                        "template": template,
                        "opening_balance": "none",
                    })
                )
                self.assertEqual(saved_template["name"], "single-account")

                with patch.object(web_api, "CONSUME_PATH", root):
                    result = asyncio.run(
                        web_api.upload_file(
                            _request_with_body(csv_body),
                            filename="statement.csv",
                            csv_template="single-account",
                        )
                    )

                csv_path = next(
                    os.path.join(root, name)
                    for name in os.listdir(root)
                    if name.endswith(".csv")
                )
                parsed = CsvParser().parse(csv_path)

            self.assertEqual(result["csv_template"], "single-account")
            self.assertEqual(parsed[0]["account_id"], "123456")

    def test_upload_rejects_empty_and_over_limit_files(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                self.assertRaises(HTTPException) as empty_error,
            ):
                asyncio.run(
                    web_api.upload_file(
                        _request_with_body(b""),
                        filename="empty.ofx",
                    )
                )

            self.assertEqual(empty_error.exception.status_code, 400)
            self.assertEqual(os.listdir(consume_dir), [])

            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                patch.object(web_api, "MAX_UPLOAD_SIZE", 4),
                self.assertRaises(HTTPException) as size_error,
            ):
                asyncio.run(
                    web_api.upload_file(
                        _request_with_body(b"12345"),
                        filename="large.ofx",
                    )
                )

            self.assertEqual(size_error.exception.status_code, 413)
            self.assertEqual(os.listdir(consume_dir), [])

    def test_worker_processes_ofx_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/uploaded.ofx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/uploaded.ofx")

    def test_worker_processes_qfx_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/uploaded.qfx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/uploaded.qfx")

    def test_worker_processes_csv_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/checking-june.csv",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/checking-june.csv")

    def test_worker_ignores_ofx_files_moved_out_of_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/uploaded.ofx",
            dest_path="consume/processed/uploaded.ofx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_not_called()


if __name__ == "__main__":
    unittest.main()
