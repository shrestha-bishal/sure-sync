import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from core.models.account import Account
from core.models.transaction_db import Transaction
from starlette.requests import Request

from web.app import transactions_page


def _request(path, query_string=b""):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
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
            patch(
                "web.app.get_transactions_page",
                return_value=([latest, older], 2, 1, 1),
            ),
        ):
            response = transactions_page(_request("/transactions"))

        html = response.body.decode("utf-8")
        self.assertIn('class="app-page transactions-page"', html)
        self.assertIn('class="app-page-header"', html)
        self.assertIn('class="app-card transactions-table-wrapper"', html)
        self.assertIn('class="app-badge transaction-status status-sent"', html)
        self.assertIn("Latest transaction", html)
        self.assertIn('data-formatted-amount="2,500.00"', html)
        self.assertIn('value=""', html)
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
        self.assertIn('id="transactions-search"', html)
        self.assertNotIn('id="transactions-status"', html)
        self.assertNotIn('class="transactions-search-button"', html)
        self.assertIn("Showing 1", html)
        self.assertIn("of 2", html)
        self.assertLess(
            html.index("Latest transaction"),
            html.index("Earlier transaction"),
        )
        self.assertNotIn('class="card', html)

    def test_search_and_pagination_query_parameters_reach_database(self):
        account = Account(
            sure_account_id="sure-account",
            bank_name="Test Bank",
            account_id="account-123",
            account_name="Everyday",
            bank_id="test-bank",
        )
        transaction = _transaction(
            26,
            "Coffee",
            datetime(2026, 12, 15, tzinfo=timezone.utc),
        )
        with (
            patch("web.app.get_accounts", return_value=[account]),
            patch(
                "web.app.get_transactions_page",
                return_value=([transaction], 26, 2, 2),
            ) as get_page,
        ):
            response = transactions_page(
                _request(
                    "/transactions",
                    b"q=everyday&page=2",
                )
            )

        get_page.assert_called_once_with(
            search_query="everyday",
            matching_account_refs=["test-bank:account-123"],
            page=2,
            page_size=25,
        )
        html = response.body.decode("utf-8")
        self.assertIn('value="everyday"', html)
        self.assertNotIn("transactions-clear-link", html)
        self.assertIn(
            'href="/transactions?q=everyday&amp;page=1"',
            html,
        )
        self.assertIn("Showing 26–26 of 26", html)


if __name__ == "__main__":
    unittest.main()
