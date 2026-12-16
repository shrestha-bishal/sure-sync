import asyncio
import base64
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from core.models.account import Account
from sure_sync.simplefin_server import (
    create_simplefin_app,
    create_setup_token,
)


def _asgi_request(app, method, url, headers=()):
    parsed_url = urlsplit(url)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": parsed_url.scheme or "http",
        "path": parsed_url.path,
        "raw_path": parsed_url.path.encode("ascii"),
        "query_string": parsed_url.query.encode("ascii"),
        "headers": list(headers),
        "server": ("testserver", 80),
        "client": ("testclient", 123),
        "root_path": "",
    }
    messages = []
    request_received = False

    async def receive():
        nonlocal request_received
        if request_received:
            return {"type": "http.disconnect"}
        request_received = True
        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    response_start = next(
        message
        for message in messages
        if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return (
        response_start["status"],
        dict(response_start["headers"]),
        response_body,
    )


class SimpleFINServerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.data_directory = Path(self.temporary_directory.name)
        self.public_base_url = "http://host.docker.internal:9001"
        self.account_mappings = [
            Account(
                bank_name="Example Bank",
                account_id=f"source-{index}",
                account_name=name,
                delivery_mode="simplefin",
                opening_balance={"amount": "100.00", "date": "2026-01-01"},
            )
            for index, name in enumerate(
                ("Checking", "Savings", "Travel"),
                start=1,
            )
        ]
        self.ledger_transactions = [
            SimpleNamespace(
                id=1,
                date="2026-12-03",
                amount="-12.50",
                description="Grocery purchase",
                is_pending=False,
            ),
            SimpleNamespace(
                id=2,
                date="2026-12-08",
                amount="125.00",
                description="Salary deposit",
                is_pending=True,
            ),
            SimpleNamespace(
                id=3,
                date="2026-12-12",
                amount="-47.80",
                description="Utility bill",
                is_pending=False,
            ),
        ]
        self.attempted_transaction_ids = []
        self.balances = {
            account.account_ref: SimpleNamespace(
                amount=Decimal(f"{1000 + index}.25"),
                as_of=date(2026, 12, 14),
                source="bank",
            )
            for index, account in enumerate(self.account_mappings, start=1)
        }
        self.app = self._create_app()

    def _transaction_loader(self, account_ref, start_date=None, end_date=None):
        return [
            transaction
            for transaction in self.ledger_transactions
            if (
                start_date is None
                or transaction.date >= start_date
            )
            and (
                end_date is None
                or transaction.date < end_date
            )
        ]

    def _attempt_recorder(self, transaction_ids):
        self.attempted_transaction_ids.extend(transaction_ids)

    def _create_app(self):
        return create_simplefin_app(
            self.data_directory,
            self.public_base_url,
            account_loader=lambda: self.account_mappings,
            transaction_loader=self._transaction_loader,
            attempt_recorder=self._attempt_recorder,
            balance_loader=lambda account_ref: self.balances[account_ref],
        )

    def _claim_access_url(self):
        setup_token = create_setup_token(
            self.data_directory,
            self.public_base_url,
        )
        claim_url = base64.b64decode(setup_token).decode("utf-8")
        parsed_claim_url = urlsplit(claim_url)
        return setup_token, claim_url, parsed_claim_url

    def test_info_advertises_simplefin_v2(self):
        status, _, response = _asgi_request(
            self.app,
            "GET",
            "http://testserver/simplefin/info",
        )

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(response), {"versions": ["2"]})

    def test_claim_is_one_time_and_persists_only_hashed_secrets(self):
        setup_token, claim_url, parsed_claim_url = self._claim_access_url()

        status, _, response = _asgi_request(
            self.app,
            "POST",
            claim_url,
        )

        self.assertEqual(status, 200)
        access_url = response.decode("utf-8")
        parsed_access_url = urlsplit(access_url)
        self.assertEqual(
            f"{parsed_access_url.scheme}://{parsed_access_url.netloc}/simplefin",
            access_url,
        )
        self.assertEqual(
            f"{parsed_access_url.hostname}:{parsed_access_url.port}",
            "host.docker.internal:9001",
        )
        self.assertTrue(parsed_access_url.username)
        self.assertTrue(parsed_access_url.password)

        repeated_status, _, _ = _asgi_request(
            self.app,
            "POST",
            claim_url,
        )
        self.assertEqual(repeated_status, 403)
        unknown_status, _, _ = _asgi_request(
            self.app,
            "POST",
            f"{self.public_base_url}/simplefin/claim/unknown-token",
        )
        self.assertEqual(unknown_status, 403)

        state_path = self.data_directory / "simplefin-state.json"
        state_contents = state_path.read_text(encoding="utf-8")
        state = json.loads(state_contents)
        self.assertNotIn(
            parsed_claim_url.path.rsplit("/", 1)[-1],
            state_contents,
        )
        self.assertNotIn(setup_token, state_contents)
        self.assertNotIn(parsed_access_url.username, state_contents)
        self.assertNotIn(parsed_access_url.password, state_contents)
        self.assertEqual(state["claim_tokens"], [])
        self.assertEqual(len(state["credentials"]), 1)
        if os.name != "nt":
            self.assertEqual(state_path.stat().st_mode & 0o777, 0o600)

    def test_accounts_requires_basic_auth_and_returns_simplefin_v2_data(self):
        _, claim_url, _ = self._claim_access_url()
        claim_app = self._create_app()
        _, _, access_response = _asgi_request(claim_app, "POST", claim_url)
        access_url = urlsplit(access_response.decode("utf-8"))
        accounts_url = f"http://testserver/simplefin/accounts"

        unauthorized_status, _, _ = _asgi_request(
            claim_app,
            "GET",
            accounts_url,
        )
        self.assertEqual(unauthorized_status, 403)

        credentials = base64.b64encode(
            f"{access_url.username}:{access_url.password}".encode("utf-8")
        ).decode("ascii")
        unauthorized_status, _, _ = _asgi_request(
            claim_app,
            "GET",
            accounts_url,
            headers=[(b"authorization", b"Basic ZmFrZTp3cm9uZw==")],
        )
        self.assertEqual(unauthorized_status, 403)

        restarted_app = self._create_app()
        status, _, response = _asgi_request(
            restarted_app,
            "GET",
            accounts_url,
            headers=[(b"authorization", f"Basic {credentials}".encode("ascii"))],
        )

        self.assertEqual(status, 200)
        account_set = json.loads(response)
        self.assertEqual(account_set["errlist"], [])
        self.assertEqual(account_set["errors"], [])
        self.assertEqual(len(account_set["connections"]), 1)
        self.assertEqual(
            [account["name"] for account in account_set["accounts"]],
            ["Checking", "Savings", "Travel"],
        )
        account_ids = [account["id"] for account in account_set["accounts"]]
        self.assertEqual(len(set(account_ids)), 3)
        self.assertTrue(all(account_id.startswith("sure-sync-") for account_id in account_ids))
        self.assertEqual(
            [account["currency"] for account in account_set["accounts"]],
            ["AUD", "AUD", "AUD"],
        )
        self.assertTrue(
            all(
                account["balance"] in {"1001.25", "1002.25", "1003.25"}
                for account in account_set["accounts"]
            )
        )
        self.assertTrue(all(
            account["balance-date"] == int(
                datetime(
                    2026,
                    12,
                    14,
                    23,
                    59,
                    59,
                    tzinfo=timezone.utc,
                ).timestamp()
            )
            for account in account_set["accounts"]
        ))
        self.assertEqual(
            account_set["accounts"][0]["org"],
            {
                "domain": "sure-sync.local",
                "sfin-url": f"{self.public_base_url}/simplefin",
            },
        )
        self.assertEqual(
            [
                transaction["id"].rsplit("-", 1)[-1]
                for transaction in account_set["accounts"][0]["transactions"]
            ],
            ["1", "2", "3"],
        )
        self.assertTrue(
            all(
                len(account["transactions"]) == 3
                for account in account_set["accounts"]
            )
        )
        self.assertTrue(
            account_set["accounts"][0]["transactions"][1]["pending"]
        )
        self.assertLess(
            float(account_set["accounts"][0]["transactions"][0]["amount"]),
            0,
        )

    def test_accounts_only_returns_simplefin_mappings(self):
        self.account_mappings[1] = self.account_mappings[1].model_copy(
            update={"delivery_mode": "push"}
        )
        _, claim_url, _ = self._claim_access_url()
        _, _, access_response = _asgi_request(self.app, "POST", claim_url)
        access_url = urlsplit(access_response.decode("utf-8"))
        credentials = base64.b64encode(
            f"{access_url.username}:{access_url.password}".encode("utf-8")
        ).decode("ascii")

        status, _, response = _asgi_request(
            self.app,
            "GET",
            "http://testserver/simplefin/accounts",
            headers=[(b"authorization", f"Basic {credentials}".encode("ascii"))],
        )

        self.assertEqual(status, 200)
        accounts = json.loads(response)["accounts"]
        self.assertEqual(
            [account["name"] for account in accounts],
            ["Checking", "Travel"],
        )

    def test_accounts_omit_unknown_balances_and_report_errlist(self):
        unknown_account = self.account_mappings[1].model_copy(
            update={"opening_balance": "none"}
        )
        self.account_mappings[1] = unknown_account
        self.balances[unknown_account.account_ref] = SimpleNamespace(
            amount=None,
            as_of=None,
            source="unknown",
        )
        _, claim_url, _ = self._claim_access_url()
        _, _, access_response = _asgi_request(self.app, "POST", claim_url)
        access_url = urlsplit(access_response.decode("utf-8"))
        credentials = base64.b64encode(
            f"{access_url.username}:{access_url.password}".encode("utf-8")
        ).decode("ascii")

        status, _, response = _asgi_request(
            self.app,
            "GET",
            "http://testserver/simplefin/accounts",
            headers=[(b"authorization", f"Basic {credentials}".encode("ascii"))],
        )

        self.assertEqual(status, 200)
        account_set = json.loads(response)
        self.assertEqual(
            [account["name"] for account in account_set["accounts"]],
            ["Checking", "Travel"],
        )
        self.assertEqual(
            account_set["errlist"],
            [
                "Account 'Savings' not served: no bank balance is available "
                "and opening_balance is 'none'. Import a statement with a "
                "balance or configure an opening balance."
            ],
        )

    def test_accounts_filters_dates_and_accepts_balances_only_and_version(self):
        _, claim_url, _ = self._claim_access_url()
        _, _, access_response = _asgi_request(self.app, "POST", claim_url)
        access_url = urlsplit(access_response.decode("utf-8"))
        credentials = base64.b64encode(
            f"{access_url.username}:{access_url.password}".encode("utf-8")
        ).decode("ascii")
        headers = [(b"authorization", f"Basic {credentials}".encode("ascii"))]

        start = int(
            datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp()
        )
        end = int(
            datetime(2026, 12, 12, tzinfo=timezone.utc).timestamp()
        )
        filtered_status, _, filtered_response = _asgi_request(
            self.app,
            "GET",
            "http://testserver/simplefin/accounts?"
            f"start-date={start}&end-date={end}&version=2",
            headers=headers,
        )
        self.assertEqual(filtered_status, 200)
        filtered_accounts = json.loads(filtered_response)["accounts"]
        dec_8_noon = int(
            datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp()
        )
        self.assertEqual(
            [
                [
                    transaction["posted"]
                    for transaction in account["transactions"]
                ]
                for account in filtered_accounts
            ],
            [[dec_8_noon] for _ in self.account_mappings],
        )

        balances_status, _, balances_response = _asgi_request(
            self.app,
            "GET",
            "http://testserver/simplefin/accounts?balances-only=1&version=1",
            headers=headers,
        )
        self.assertEqual(balances_status, 200)
        balances_accounts = json.loads(balances_response)["accounts"]
        self.assertEqual(len(balances_accounts), 3)
        self.assertTrue(
            all(account["transactions"] == [] for account in balances_accounts)
        )
        self.assertTrue(
            all(
                account["balance"] in {"1001.25", "1002.25", "1003.25"}
                for account in balances_accounts
            )
        )


if __name__ == "__main__":
    unittest.main()
