import asyncio
import errno
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from requests.exceptions import ConnectionError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool
from starlette.requests import Request
import yaml

from core import account_config, db
from core.models.account import Account
from core.services import account_service
from web.routes import api as account_api


class AccountConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.config_path = os.path.join(self.temp_dir.name, "config.yml")
        self.config_patch = patch.object(account_config, "CONFIG_PATH", self.config_path)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        account_config.save_accounts([])

    def _create_legacy_engine(self, accounts, syncs=(), transactions=()):
        test_engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(test_engine.dispose)
        with test_engine.begin() as connection:
            connection.execute(text(
                'CREATE TABLE "account" ('
                "id INTEGER PRIMARY KEY, sure_account_id VARCHAR NOT NULL, "
                "bank_name VARCHAR NOT NULL, account_id VARCHAR NOT NULL, "
                "account_name VARCHAR NOT NULL, created_at DATETIME, "
                "updated_at DATETIME, bank_id VARCHAR, notes VARCHAR)"
            ))
            connection.execute(text(
                'CREATE TABLE "accountsync" ('
                "id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, "
                "last_synced_at DATETIME NOT NULL, created_at DATETIME NOT NULL)"
            ))
            connection.execute(text(
                'CREATE TABLE "transaction" ('
                "id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, "
                "date VARCHAR NOT NULL, description VARCHAR NOT NULL, "
                "amount FLOAT NOT NULL, currency VARCHAR NOT NULL, "
                "nature VARCHAR NOT NULL, is_successful BOOLEAN NOT NULL, "
                "is_duplicate BOOLEAN NOT NULL, message VARCHAR, created_at DATETIME)"
            ))
            if accounts:
                connection.execute(
                    text(
                        'INSERT INTO "account" VALUES '
                        "(:id, :sure_account_id, :bank_name, :account_id, "
                        ":account_name, :created_at, :updated_at, :bank_id, :notes)"
                    ),
                    accounts,
                )
            if syncs:
                connection.execute(
                    text(
                        'INSERT INTO "accountsync" VALUES '
                        "(:id, :account_id, :last_synced_at, :created_at)"
                    ),
                    syncs,
                )
            if transactions:
                connection.execute(
                    text(
                        'INSERT INTO "transaction" VALUES '
                        "(:id, :account_id, :date, :description, :amount, "
                        ":currency, :nature, :is_successful, :is_duplicate, "
                        ":message, :created_at)"
                    ),
                    transactions,
                )
        return test_engine

    def _legacy_account(self, account_id, sure_account_id, source_id="123456789"):
        return {
            "id": account_id,
            "sure_account_id": sure_account_id,
            "bank_name": "Example Bank",
            "account_id": source_id,
            "account_name": "Everyday",
            "created_at": "2024-01-01 00:00:00",
            "updated_at": "2024-01-01 00:00:00",
            "bank_id": None,
            "notes": None,
        }

    def _legacy_sync(self, account_sync_id, account_id):
        return {
            "id": account_sync_id,
            "account_id": account_id,
            "last_synced_at": "2024-01-02 00:00:00",
            "created_at": "2024-01-01 00:00:00",
        }

    def _legacy_transaction(self, transaction_id, account_id):
        return {
            "id": transaction_id,
            "account_id": account_id,
            "date": "2024-01-01",
            "description": "Coffee",
            "amount": 4.5,
            "currency": "AUD",
            "nature": "expense",
            "is_successful": 1,
            "is_duplicate": 0,
            "message": None,
            "created_at": "2024-01-02 00:00:00",
        }

    def _migrate(self, test_engine):
        with (
            patch.object(db, "engine", test_engine),
            patch.object(
                db,
                "DB_PATH",
                os.path.join(self.temp_dir.name, "test.db"),
            ),
        ):
            db.init_db()

    def test_null_bank_id_uses_empty_prefix_and_round_trips(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id="",
        )

        account_config.save_accounts([account])

        loaded = account_config.load_accounts()
        self.assertEqual(account_config.account_ref(None, "123456789"), ":123456789")
        self.assertIsNone(loaded[0].bank_id)
        self.assertEqual(loaded[0].account_ref, ":123456789")

    def test_account_csv_import_round_trips_and_is_nullable(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            csv_import={
                "template": "checking",
                "filename_pattern": "checking-*.csv",
            },
        )

        account_config.save_accounts([account])
        loaded = account_config.load_accounts()

        self.assertEqual(loaded[0].csv_import.template, "checking")
        self.assertEqual(
            loaded[0].csv_import.filename_pattern,
            "checking-*.csv",
        )

        account_config.save_accounts([loaded[0].model_copy(update={"csv_import": None})])
        self.assertIsNone(account_config.load_accounts()[0].csv_import)

    def test_delivery_mode_defaults_to_push_and_round_trips(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
        )

        account_config.save_accounts([account])
        self.assertEqual(account_config.load_accounts()[0].delivery_mode, "push")

        simplefin_account = account.model_copy(
            update={"delivery_mode": "simplefin"}
        )
        account_config.save_accounts([simplefin_account])
        self.assertEqual(
            account_config.load_accounts()[0].delivery_mode,
            "simplefin",
        )

    def test_existing_yaml_without_delivery_mode_defaults_to_push(self):
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(
                {
                    "accounts": [{
                        "sure_account_id": "42",
                        "bank_name": "Example Bank",
                        "account_id": "123456789",
                        "account_name": "Everyday",
                    }]
                },
                config_file,
            )

        self.assertEqual(account_config.load_accounts()[0].delivery_mode, "push")

    def test_invalid_delivery_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            Account(
                sure_account_id="42",
                bank_name="Example Bank",
                account_id="123456789",
                account_name="Everyday",
                delivery_mode="sync",
            )

    def test_account_csv_import_filename_patterns_must_be_unique(self):
        accounts = [
            Account(
                sure_account_id="42",
                bank_name="Example Bank",
                account_id="123",
                account_name="Checking",
                csv_import={
                    "template": "checking",
                    "filename_pattern": "checking-*.csv",
                },
            ),
            Account(
                sure_account_id="43",
                bank_name="Example Bank",
                account_id="456",
                account_name="Savings",
                csv_import={
                    "template": "savings",
                    "filename_pattern": "CHECKING-*.CSV",
                },
            ),
        ]

        with self.assertRaisesRegex(ValueError, "already assigned"):
            account_config.save_accounts(accounts)

    def test_account_csv_import_requires_a_filename_pattern(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123",
            account_name="Checking",
            csv_import={
                "template": "checking",
                "filename_pattern": None,
            },
        )

        with self.assertRaisesRegex(ValueError, "requires a CSV filename pattern"):
            account_config.save_accounts([account])

    def test_save_accounts_preserves_csv_templates(self):
        csv_templates = {
            "checking": {
                "filename_pattern": "checking-*.csv",
                "delimiter": ",",
            }
        }
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            yaml.safe_dump(
                {"accounts": [], "csv_templates": csv_templates},
                config_file,
            )

        account_config.save_accounts([])

        with open(self.config_path, "r", encoding="utf-8") as config_file:
            saved_config = yaml.safe_load(config_file)
        self.assertEqual(saved_config["csv_templates"], csv_templates)

    def test_opening_balance_survives_account_config_round_trip(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            opening_balance={
                "amount": "-1250.75",
                "date": "2026-06-30",
            },
        )

        account_config.save_accounts([account])
        loaded = account_config.load_accounts()[0]

        self.assertEqual(loaded.opening_balance.amount, Decimal("-1250.75"))
        self.assertEqual(loaded.opening_balance.date, date(2026, 6, 30))

    def test_saving_csv_account_preserves_opening_balance(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            csv_import={
                "template": "checking",
                "filename_pattern": "checking-*.csv",
            },
            opening_balance={
                "amount": "500.00",
                "date": "2026-06-30",
            },
        )

        account_config.save_account_with_csv_template(
            account,
            previous_account_ref=None,
            template_name="checking",
            template={"delimiter": ","},
        )

        loaded = account_config.load_accounts()[0]
        self.assertEqual(loaded.opening_balance.amount, Decimal("500.00"))
        self.assertEqual(loaded.opening_balance.date, date(2026, 6, 30))

    def test_saving_csv_templates_preserves_account_config(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )
        account_service.create_account(account)

        account_config.save_csv_templates({
            "checking": {"filename_pattern": "checking-*.csv"},
        })

        self.assertEqual(account_service.get_accounts(), [account])

    def test_save_falls_back_when_replacing_a_mounted_config_file(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )

        with patch.object(
            account_config.os,
            "replace",
            side_effect=OSError(errno.EBUSY, "device or resource busy"),
        ):
            account_config.save_accounts([account])

        self.assertEqual(account_config.load_accounts(), [account])
        self.assertEqual(os.listdir(self.temp_dir.name), ["config.yml"])

    def test_save_falls_back_when_temporary_file_creation_is_denied(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )

        with patch.object(
            account_config.tempfile,
            "NamedTemporaryFile",
            side_effect=PermissionError(errno.EACCES, "permission denied"),
        ):
            account_config.save_accounts([account])

        self.assertEqual(account_config.load_accounts(), [account])

    def test_account_mapping_crud_uses_source_account_ref(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )

        account_service.create_account(account)
        self.assertEqual(
            account_service.get_account_by_ref(":123456789"),
            account,
        )

        updated = account.model_copy(update={"account_name": "Savings"})
        self.assertTrue(account_service.update_account(":123456789", updated))
        self.assertEqual(account_service.get_accounts()[0].account_name, "Savings")
        self.assertTrue(account_service.delete_account(":123456789"))
        self.assertEqual(account_service.get_accounts(), [])

    def test_duplicate_source_account_ref_is_rejected(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )
        account_service.create_account(account)

        with self.assertRaises(account_service.DuplicateAccountMapping):
            account_service.create_account(
                account.model_copy(update={"sure_account_id": "43"})
            )

    def test_account_api_routes_use_derived_reference(self):
        account = Account(
            sure_account_id="42",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )

        created = asyncio.run(account_api.create_accounts(account))
        self.assertEqual(created["account"]["account_ref"], ":123456789")

        loaded = asyncio.run(account_api.get_account(":123456789"))
        self.assertEqual(loaded["sure_account_id"], "42")

        updated = account.model_copy(update={"sure_account_id": "43"})
        self.assertTrue(
            asyncio.run(account_api.edit_account(":123456789", updated))["success"]
        )

        self.assertTrue(
            asyncio.run(account_api.remove_account(":123456789"))["success"]
        )
        with self.assertRaises(HTTPException) as error:
            asyncio.run(account_api.get_account(":123456789"))
        self.assertEqual(error.exception.status_code, 404)

    def test_web_can_load_without_sure_api(self):
        from unittest.mock import Mock

        from web import app as web_app

        with patch.object(web_app, "api_client", None):
            accounts, error = web_app._fetch_sure_accounts()
        self.assertEqual(accounts, [])
        self.assertIn("not configured", error)

        unavailable_client = Mock()
        unavailable_client.get_accounts.side_effect = ConnectionError(
            "connection refused"
        )
        with patch.object(web_app, "api_client", unavailable_client):
            accounts, error = web_app._fetch_sure_accounts()
        self.assertEqual(accounts, [])
        self.assertIn("connection refused", error)

    def test_dashboard_and_mapping_editor_render_without_sure(self):
        from web import app as web_app

        account_config.save_accounts([
            Account(
                bank_name="Example Bank",
                account_id="simplefin-1234",
                account_name="SimpleFIN Checking",
                delivery_mode="simplefin",
            )
        ])
        request = Request({
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 123),
        })

        with (
            patch.object(web_app, "api_client", None),
            patch(
                "web.app.get_balance",
                return_value=SimpleNamespace(
                    amount=Decimal("25.00"),
                    as_of=date(2026, 6, 30),
                    source="estimated",
                ),
            ),
        ):
            dashboard = web_app.home(request)
            settings = web_app.accounts(request)

        self.assertIn("Sure API is not configured", dashboard.body.decode())
        self.assertIn("25.00 · 2026-06-30 · estimated", dashboard.body.decode())
        self.assertIn('name="sure_account_id"', settings.body.decode())
        self.assertIn('type="text"', settings.body.decode())
        self.assertIn('name="delivery_mode"', settings.body.decode())

    def test_dashboard_displays_sure_account_name(self):
        from unittest.mock import Mock

        from web import app as web_app

        account_config.save_accounts([
            Account(
                sure_account_id="42",
                bank_name="Example Bank",
                account_id="123456789",
                account_name="Everyday",
                bank_id=None,
            )
        ])

        request = Request({
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 123),
        })
        sure_client = Mock()
        sure_client.get_accounts.return_value = [{
            "id": "42",
            "name": "Transaction Account",
            "currency": "AUD",
        }]
        sure_client.get_transactions.return_value = {"transactions": []}

        with patch.object(web_app, "api_client", sure_client):
            dashboard = web_app.home(request)
            settings = web_app.accounts(request)

        for response in (dashboard, settings):
            body = response.body.decode()
            self.assertIn("Transaction Account (AUD)", body)
            self.assertNotIn("Sure account ID 42", body)

    def test_legacy_account_table_is_exported_and_removed(self):
        test_engine = self._create_legacy_engine(
            accounts=[self._legacy_account(7, "42")],
            syncs=[self._legacy_sync(1, 7)],
            transactions=[self._legacy_transaction(2, 7)],
        )
        self._migrate(test_engine)

        tables = set(inspect(test_engine).get_table_names())
        self.assertNotIn("account", tables)
        with test_engine.connect() as connection:
            sync = connection.execute(
                text(
                    'SELECT account_ref, last_synced_at FROM "account_sync"'
                )
            ).one()
            transaction = connection.execute(
                text(
                    'SELECT account_ref, description, amount, source_format, '
                    'delivery_mode, delivery_status FROM "transactions"'
                )
            ).one()
        self.assertNotIn("accountsync", tables)
        self.assertNotIn("transaction", tables)
        self.assertIn("account_sync", tables)
        self.assertIn("transactions", tables)
        self.assertEqual(sync.account_ref, ":123456789")
        self.assertTrue(str(sync.last_synced_at).startswith("2024-01-02"))
        self.assertEqual(transaction.account_ref, ":123456789")
        self.assertEqual(transaction.description, "Coffee")
        self.assertEqual(transaction.amount, "-4.5")
        self.assertEqual(transaction.source_format, "legacy")
        self.assertEqual(transaction.delivery_mode, "push")
        self.assertEqual(transaction.delivery_status, "sent")
        self.assertEqual(account_config.load_accounts()[0].sure_account_id, "42")

    def test_existing_new_tables_merge_and_remove_legacy_tables(self):
        test_engine = self._create_legacy_engine(
            accounts=[self._legacy_account(7, "42")],
            syncs=[self._legacy_sync(1, 7)],
            transactions=[self._legacy_transaction(2, 7)],
        )
        db.SQLModel.metadata.create_all(test_engine)
        with test_engine.begin() as connection:
            connection.execute(
                db.AccountSync.__table__.insert(),
                {
                    "account_ref": ":123456789",
                    "last_synced_at": datetime(2024, 1, 3, tzinfo=timezone.utc),
                    "created_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
                },
            )
            connection.execute(
                db.Transaction.__table__.insert(),
                {
                    "account_ref": ":123456789",
                    "source_format": "csv",
                    "source_transaction_id": None,
                    "fingerprint": "v1:existing",
                    "date": "2024-01-03",
                    "description": "Salary",
                    "amount": "20.00",
                    "currency": "AUD",
                    "payee": None,
                    "is_pending": False,
                    "delivery_mode": "simplefin",
                    "delivery_status": None,
                    "external_id": None,
                    "message": None,
                    "created_at": datetime(2024, 1, 3, tzinfo=timezone.utc),
                    "last_attempt_at": None,
                },
            )

        self._migrate(test_engine)

        tables = set(inspect(test_engine).get_table_names())
        self.assertNotIn("accountsync", tables)
        self.assertNotIn("transaction", tables)
        with test_engine.connect() as connection:
            transactions = connection.execute(
                text(
                    'SELECT description FROM "transactions" ORDER BY description'
                )
            ).scalars().all()
            last_synced_at = connection.execute(
                text(
                    'SELECT last_synced_at FROM "account_sync" '
                    'WHERE account_ref = :account_ref'
                ),
                {"account_ref": ":123456789"},
            ).scalar_one()
        self.assertEqual(transactions, ["Coffee", "Salary"])
        self.assertTrue(str(last_synced_at).startswith("2024-01-03"))

    def test_orphaned_history_is_preserved_as_legacy_reference(self):
        test_engine = self._create_legacy_engine(
            accounts=[self._legacy_account(7, "42")],
            syncs=[self._legacy_sync(1, 8)],
            transactions=[self._legacy_transaction(2, 9)],
        )

        self._migrate(test_engine)

        with test_engine.connect() as connection:
            sync_ref = connection.execute(
                text('SELECT account_ref FROM "account_sync"')
            ).scalar_one()
            transaction_ref = connection.execute(
                text('SELECT account_ref FROM "transactions"')
            ).scalar_one()
        self.assertEqual(sync_ref, "legacy-account-id:8")
        self.assertEqual(transaction_ref, "legacy-account-id:9")
        self.assertNotIn("account", set(inspect(test_engine).get_table_names()))

    def test_conflicting_legacy_mappings_require_an_explicit_config_choice(self):
        test_engine = self._create_legacy_engine(
            accounts=[
                self._legacy_account(7, "42"),
                self._legacy_account(8, "43"),
            ],
        )

        with self.assertRaisesRegex(RuntimeError, "explicit config.yml choice"):
            self._migrate(test_engine)

        self.assertIn("account", set(inspect(test_engine).get_table_names()))

    def test_existing_config_resolves_duplicate_legacy_mapping(self):
        chosen_mapping = Account(
            sure_account_id="43",
            bank_name="Example Bank",
            account_id="123456789",
            account_name="Everyday",
            bank_id=None,
        )
        account_config.save_accounts([chosen_mapping])
        test_engine = self._create_legacy_engine(
            accounts=[
                self._legacy_account(7, "42"),
                self._legacy_account(8, "43"),
            ],
            syncs=[self._legacy_sync(1, 7), self._legacy_sync(2, 8)],
        )

        self._migrate(test_engine)

        self.assertEqual(account_config.load_accounts(), [chosen_mapping])
        with test_engine.connect() as connection:
            refs = connection.execute(
                text('SELECT account_ref FROM "account_sync" ORDER BY id')
            ).scalars().all()
        self.assertEqual(refs, [":123456789", ":123456789"])


if __name__ == "__main__":
    unittest.main()
