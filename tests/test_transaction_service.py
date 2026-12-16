import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from core.helpers.transaction_fingerprint import transaction_fingerprint
from core.models.transaction_db import Transaction as TransactionDb
from core.services import transaction_service


class TransactionServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)
        SQLModel.metadata.create_all(self.engine)
        self.engine_patch = patch.object(
            transaction_service,
            "engine",
            self.engine,
        )
        self.engine_patch.start()
        self.addCleanup(self.engine_patch.stop)

    def _store(
        self,
        *,
        mode="push",
        fingerprint="v1:test",
        source_id=None,
        is_pending=False,
        amount="-12.50",
        description="Coffee",
    ):
        return transaction_service.store_imported_transaction(
            account_ref="bank:account",
            source_format="csv",
            source_transaction_id=source_id,
            fingerprint=fingerprint,
            date="2026-12-14",
            description=description,
            amount=amount,
            currency="AUD",
            payee=None,
            is_pending=is_pending,
            delivery_mode=mode,
        )

    def test_transaction_search_is_applied_before_pagination(self):
        first, _ = self._store(
            fingerprint="v1:coffee-beans",
            description="Coffee beans",
            amount="-2.00",
        )
        self._store(
            fingerprint="v1:coffee-subscription",
            description="Coffee subscription",
            amount="-3.00",
        )
        self._store(
            fingerprint="v1:tea",
            description="Tea",
            amount="-1.00",
        )
        transaction_service.update_delivery_result(first.id, "sent")

        first_page, total_count, page, total_pages = (
            transaction_service.get_transactions_page(
                search_query="coffee",
                page=1,
                page_size=1,
            )
        )
        second_page, _, second_page_number, _ = (
            transaction_service.get_transactions_page(
                search_query="coffee",
                page=2,
                page_size=1,
            )
        )
        self.assertEqual(total_count, 2)
        self.assertEqual(page, 1)
        self.assertEqual(total_pages, 2)
        self.assertEqual(second_page_number, 2)
        self.assertEqual(len(first_page), 1)
        self.assertEqual(len(second_page), 1)
        self.assertNotEqual(first_page[0].id, second_page[0].id)

    def test_transaction_search_matches_grouped_amount_input(self):
        transaction, _ = self._store(
            fingerprint="v1:rent",
            description="Rent",
            amount="2500.00",
        )

        results, total_count, _, _ = (
            transaction_service.get_transactions_page(
                search_query="$2,500.00",
            )
        )

        self.assertEqual(total_count, 1)
        self.assertEqual(results[0].id, transaction.id)

    def test_import_is_deduplicated_and_keeps_exact_amount_text(self):
        first, created = self._store()
        repeated, repeated_created = self._store()

        self.assertTrue(created)
        self.assertFalse(repeated_created)
        self.assertEqual(first.id, repeated.id)
        self.assertEqual(first.amount, "-12.50")
        self.assertEqual(first.delivery_status, "pending")
        self.assertEqual(first.delivery_mode, "push")

    def test_fingerprint_occurrences_distinguish_identical_transactions(self):
        first_fingerprint = transaction_fingerprint(
            "bank:account",
            "2026-12-14",
            "-5.50",
            "AUD",
            "coffee shop",
            occurrence=1,
        )
        second_fingerprint = transaction_fingerprint(
            "bank:account",
            "2026-12-14",
            "-5.50",
            "AUD",
            "coffee shop",
            occurrence=2,
        )

        self.assertNotEqual(first_fingerprint, second_fingerprint)

    def test_push_result_updates_status_timestamp_and_external_id(self):
        transaction, _ = self._store()

        updated = transaction_service.update_delivery_result(
            transaction.id,
            "sent",
            message="created",
            external_id="sure-transaction-42",
        )

        self.assertEqual(updated.delivery_status, "sent")
        self.assertEqual(updated.message, "created")
        self.assertEqual(updated.external_id, "sure-transaction-42")
        self.assertIsNotNone(updated.last_attempt_at)

    def test_claimed_external_ids_are_scoped_to_account(self):
        first, _ = self._store()
        second, _ = self._store(
            fingerprint="v1:other",
            amount="-2.00",
        )
        other_account = transaction_service.store_imported_transaction(
            account_ref="bank:other-account",
            source_format="csv",
            source_transaction_id=None,
            fingerprint="v1:other-account",
            date="2026-12-14",
            description="Tea",
            amount="-1.00",
            currency="AUD",
            payee=None,
            is_pending=False,
            delivery_mode="push",
        )[0]
        transaction_service.update_delivery_result(
            first.id,
            "duplicate",
            external_id="sure-transaction-1",
        )
        transaction_service.update_delivery_result(
            second.id,
            "sent",
            external_id="sure-transaction-2",
        )
        transaction_service.update_delivery_result(
            other_account.id,
            "duplicate",
            external_id="sure-transaction-other",
        )

        self.assertEqual(
            transaction_service.get_claimed_external_ids("bank:account"),
            {"sure-transaction-1", "sure-transaction-2"},
        )

    def test_updates_since_includes_status_changes_to_existing_rows(self):
        transaction, _ = self._store()
        since = datetime.now(timezone.utc)

        updated = transaction_service.update_delivery_result(
            transaction.id,
            "sent",
            message="created",
            external_id="sure-transaction-42",
        )

        rows = transaction_service.get_transactions_updated_since(since)

        self.assertEqual([row.id for row in rows], [updated.id])
        self.assertEqual(rows[0].delivery_status, "sent")

    def test_simplefin_rows_have_no_push_status_and_are_queryable(self):
        transaction, _ = self._store(
            mode="simplefin",
            fingerprint="v1:simplefin",
        )

        rows = transaction_service.get_simplefin_transactions(
            "bank:account",
            start_date="2026-12-14",
            end_date="2026-12-15",
        )

        self.assertIsNone(transaction.delivery_status)
        self.assertEqual([row.id for row in rows], [transaction.id])

        transaction_service.mark_transactions_attempted([transaction.id])
        attempted = transaction_service.get_simplefin_transactions(
            "bank:account"
        )[0]
        self.assertIsNone(attempted.delivery_status)
        self.assertIsNotNone(attempted.last_attempt_at)

    def test_existing_transaction_keeps_its_delivery_mode_snapshot(self):
        original, _ = self._store()

        updated, created = self._store(
            mode="simplefin",
            fingerprint="v1:test",
        )

        self.assertFalse(created)
        self.assertEqual(updated.id, original.id)
        self.assertEqual(updated.delivery_mode, "push")

    def test_bank_id_allows_pending_transaction_to_become_posted(self):
        pending, created = self._store(
            fingerprint="v1:source-id",
            source_id="fitid-1",
            is_pending=True,
        )
        posted, posted_created = self._store(
            fingerprint="v1:source-id",
            source_id="fitid-1",
            is_pending=False,
            amount="-12.75",
        )

        self.assertTrue(created)
        self.assertFalse(posted_created)
        self.assertEqual(posted.id, pending.id)
        self.assertFalse(posted.is_pending)
        self.assertEqual(posted.amount, "-12.75")


if __name__ == "__main__":
    unittest.main()
