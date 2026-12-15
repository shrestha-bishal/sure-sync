import unittest
from unittest.mock import Mock, patch

from core.clients.transactions_client import TransactionsClient
from core.models.transaction import Transaction


class TransactionsClientTests(unittest.TestCase):
    def setUp(self):
        self.base = Mock()
        self.client = TransactionsClient(self.base)
        self.transaction = Transaction(
            account_id="sure-account",
            date="2026-06-01",
            amount=-12.50,
            name="Coffee",
            currency="AUD",
            nature="expense",
        )

    def test_finds_an_unclaimed_exact_transaction_match(self):
        existing_transactions = [
            {
                "id": "claimed-id",
                "account_id": "sure-account",
                "date": "2026-06-01",
                "amount": "12.50",
                "name": "Coffee",
                "currency": "AUD",
            },
            {
                "id": "available-id",
                "account_id": "sure-account",
                "date": "2026-06-01",
                "amount": "12.5",
                "name": "  Coffee  ",
                "currency": "aud",
            },
        ]

        match_id = self.client.find_unclaimed_match_id(
            self.transaction,
            existing_transactions,
            {"claimed-id"},
        )

        self.assertEqual(match_id, "available-id")

    def test_does_not_match_different_amount_or_currency(self):
        existing = {
            "id": "different-transaction",
            "account_id": "sure-account",
            "date": "2026-06-01",
            "amount": "12.51",
            "name": "Coffee",
            "currency": "AUD",
        }

        self.assertIsNone(
            self.client.find_unclaimed_match_id(
                self.transaction,
                [existing],
                set(),
            )
        )

        existing["amount"] = "12.50"
        existing["currency"] = "USD"
        self.assertIsNone(
            self.client.find_unclaimed_match_id(
                self.transaction,
                [existing],
                set(),
            )
        )

    def test_create_sends_external_idempotency_key_without_preflight_query(self):
        transaction = Transaction(
            account_id="sure-account",
            date="2026-06-01",
            amount=-12.50,
            name="Coffee",
            currency="AUD",
            nature="expense",
            external_id="v1:transaction-fingerprint",
            source="sure-sync",
        )
        self.base.post.return_value = {"transaction": {"id": "created-id"}}

        with patch("core.clients.transactions_client.log"):
            result = self.client.create(transaction)

        self.base.post.assert_called_once_with(
            "/transactions",
            json={"transaction": transaction.to_json()},
        )
        self.base.get.assert_not_called()
        self.assertEqual(result.external_id, "created-id")
        self.assertEqual(
            transaction.to_json()["external_id"],
            "v1:transaction-fingerprint",
        )
        self.assertEqual(transaction.to_json()["source"], "sure-sync")


if __name__ == "__main__":
    unittest.main()
