import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from core.models.account import Account
from core.models.transaction_db import Transaction
from starlette.requests import Request

from web.app import transactions_page


def _request(path):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 123),
    })


def _transaction(transaction_id, description, created_at):
    return Transaction(
        id=transaction_id,
        account_ref="test-bank:account-123",
        source_format="ofx",
        fingerprint=f"fingerprint-{transaction_id}",
        date="2026-12-15",
        description=description,
        amount="-12.50",
        currency="AUD",
        delivery_mode="push",
        delivery_status="sent",
        created_at=created_at,
    )


class TransactionsPageTests(unittest.TestCase):
    def test_page_lists_latest_transactions_with_account_and_delivery_details(self):
        account = Account(
            sure_account_id="sure-account",
            bank_name="Test Bank",
            account_id="account-123",
            account_name="Everyday",
            bank_id="test-bank",
        )
        older = _transaction(
            1,
            "Earlier transaction",
            datetime(2026, 12, 14, tzinfo=timezone.utc),
        )
        latest = _transaction(
            2,
            "Latest transaction",
            datetime(2026, 12, 15, tzinfo=timezone.utc),
        )
        latest.amount = "2500"

        with (
            patch("web.app.get_accounts", return_value=[account]),
            patch("web.app.get_all_transactions", return_value=[older, latest]),
        ):
            response = transactions_page(_request("/transactions"))

        html = response.body.decode("utf-8")
        self.assertIn("Latest transaction", html)
        self.assertIn('data-formatted-amount="2,500.00"', html)
        self.assertIn(
            '<span class="transaction-amount">2,500.00</span>',
            html,
        )
        self.assertNotIn("<small>AUD</small>", html)
        self.assertIn("<dt>Type</dt>", html)
        self.assertIn(
            "Select a transaction to view its details.",
            html,
        )
        self.assertIn("Everyday", html)
        self.assertIn("AUD", html)
        self.assertIn("Sent", html)
        self.assertIn('data-delivery-mode="push"', html)
        self.assertIn('role="dialog"', html)
        self.assertIn(">Overview<", html)
        self.assertIn(">Delivery<", html)
        self.assertIn(">Identifiers<", html)
        self.assertIn('data-source="ofx"', html)
        self.assertIn('data-detail-account-ref="xxxbank:xxx-123"', html)
        self.assertNotIn("test-bank:account-123", html)
        self.assertNotIn('data-account-ref="test-bank:account-123"', html)
        self.assertEqual(html.count('scope="col"'), 5)
        self.assertIn(
            'aria-label="Open transaction details for Latest transaction"',
            html,
        )
        self.assertNotIn("transaction-view-button", html)
        self.assertIn('href="/transactions"', html)
        self.assertIn('aria-current="page"', html)
        self.assertNotIn("transactions-search", html)
        self.assertNotIn("transactions-status-filter", html)
        self.assertNotIn("transactions-mode-filter", html)
        self.assertLess(
            html.index("Latest transaction"),
            html.index("Earlier transaction"),
        )
        self.assertNotIn('class="card', html)


if __name__ == "__main__":
    unittest.main()
