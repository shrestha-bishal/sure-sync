import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, select

from core.models.account import Account
from core.models.account_balance import AccountBalance
from core.services import balance_service
from core.services import transaction_service
from core.services.transaction_service import store_imported_transaction


class BalanceServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)
        SQLModel.metadata.create_all(self.engine)
        self.engine_patch = patch.object(balance_service, "engine", self.engine)
        self.engine_patch.start()
        self.addCleanup(self.engine_patch.stop)
        self.transaction_engine_patch = patch.object(
            transaction_service,
            "engine",
            self.engine,
        )
        self.transaction_engine_patch.start()
        self.addCleanup(self.transaction_engine_patch.stop)
        self.account = Account(
            bank_name="Example Bank",
            account_id="123",
            account_name="Checking",
            bank_id="example",
            delivery_mode="simplefin",
            opening_balance={"amount": "100.25", "date": "2026-06-01"},
        )
        self.accounts_patch = patch.object(
            balance_service,
            "load_accounts",
            return_value=[self.account],
        )
        self.accounts_patch.start()
        self.addCleanup(self.accounts_patch.stop)

    def _store_transaction(
        self,
        *,
        fingerprint,
        amount,
        transaction_date,
        pending=False,
        delivery_mode="push",
    ):
        return store_imported_transaction(
            account_ref=self.account.account_ref,
            source_format="csv",
            source_transaction_id=None,
            fingerprint=fingerprint,
            date=transaction_date,
            description="Transaction",
            amount=amount,
            currency="AUD",
            payee=None,
            is_pending=pending,
            delivery_mode=delivery_mode,
        )[0]

    def test_bank_balance_replaces_same_or_newer_dates_but_not_older(self):
        self.assertTrue(balance_service.save_bank_balance(
            self.account.account_ref,
            Decimal("250.10"),
            date(2026, 6, 4),
        ))
        self.assertFalse(balance_service.save_bank_balance(
            self.account.account_ref,
            "999.99",
            date(2026, 6, 3),
        ))
        self.assertTrue(balance_service.save_bank_balance(
            self.account.account_ref,
            "-12.30",
            date(2026, 6, 4),
        ))

        balance = balance_service.get_balance(self.account.account_ref)

        self.assertEqual(balance.amount, Decimal("-12.30"))
        self.assertEqual(balance.as_of, date(2026, 6, 4))
        self.assertEqual(balance.source, "bank")

    def test_bank_reported_balance_presence(self):
        self.assertFalse(
            balance_service.has_bank_reported_balance(
                self.account.account_ref
            )
        )

        balance_service.save_bank_balance(
            self.account.account_ref,
            "100.00",
            date(2026, 6, 2),
        )

        self.assertTrue(
            balance_service.has_bank_reported_balance(
                self.account.account_ref
            )
        )

    def test_old_bank_balance_rolls_forward_from_later_nonpending_transactions(self):
        balance_service.save_bank_balance(
            self.account.account_ref,
            "2000.00",
            date(2026, 3, 31),
        )
        self._store_transaction(
            fingerprint="csv-after-bank-1",
            amount="-25.50",
            transaction_date="2026-12-01",
            delivery_mode="simplefin",
        )
        self._store_transaction(
            fingerprint="csv-after-bank-2",
            amount="10.00",
            transaction_date="2026-12-03",
            delivery_mode="push",
        )
        self._store_transaction(
            fingerprint="pending-after-bank",
            amount="500.00",
            transaction_date="2026-12-05",
            pending=True,
        )

        balance = balance_service.get_balance(self.account.account_ref)

        self.assertEqual(balance.amount, Decimal("1984.50"))
        self.assertEqual(balance.as_of, date(2026, 12, 3))
        self.assertEqual(balance.source, "estimated")
        with Session(self.engine) as session:
            saved_snapshot = session.exec(
                select(AccountBalance).where(
                    AccountBalance.account_ref == self.account.account_ref
                )
            ).one()
        self.assertEqual(saved_snapshot.amount, "2000.00")
        self.assertEqual(saved_snapshot.as_of, date(2026, 3, 31))

    def test_estimate_combines_push_and_simplefin_transactions(self):
        opening_date = self._store_transaction(
            fingerprint="opening-date",
            amount="-40.00",
            transaction_date="2026-06-01",
        )
        push_row = self._store_transaction(
            fingerprint="push-posted",
            amount="-10.25",
            transaction_date="2026-06-02",
        )
        repeated_push_row = self._store_transaction(
            fingerprint="push-posted",
            amount="-10.25",
            transaction_date="2026-06-02",
        )
        simplefin_row = self._store_transaction(
            fingerprint="simplefin-posted",
            amount="5.00",
            transaction_date="2026-06-03",
            delivery_mode="simplefin",
        )
        self._store_transaction(
            fingerprint="pending-row",
            amount="100.00",
            transaction_date="2026-06-04",
            pending=True,
            delivery_mode="simplefin",
        )

        balance = balance_service.get_balance(self.account.account_ref)

        self.assertNotEqual(opening_date.id, push_row.id)
        self.assertEqual(push_row.id, repeated_push_row.id)
        self.assertEqual(push_row.delivery_mode, "push")
        self.assertEqual(simplefin_row.delivery_mode, "simplefin")
        self.assertEqual(balance.amount, Decimal("95.00"))
        self.assertEqual(balance.as_of, date(2026, 6, 3))
        self.assertEqual(balance.source, "estimated")

    def test_without_configured_account_returns_unknown(self):
        with patch.object(
            balance_service,
            "load_accounts",
            return_value=[],
        ):
            balance = balance_service.get_balance(self.account.account_ref)

        self.assertIsNone(balance.amount)
        self.assertIsNone(balance.as_of)
        self.assertEqual(balance.source, "unknown")


if __name__ == "__main__":
    unittest.main()
