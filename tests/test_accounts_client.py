import unittest
from unittest.mock import Mock, call

from core.clients.accounts_client import AccountsClient
from core.clients.api_client import ApiClient


class AccountsClientTests(unittest.TestCase):
    def setUp(self):
        self.base = Mock()
        self.base.base_url = "https://sure.example/api/v1"
        self.client = AccountsClient(self.base)

    def test_list_fetches_every_page(self):
        first_page = [{"id": f"account-{index}"} for index in range(25)]
        second_page = [{"id": f"account-{index}"} for index in range(25, 28)]
        self.base.get.side_effect = [
            {
                "accounts": first_page,
                "pagination": {"page": 1, "total_pages": 2},
            },
            {
                "accounts": second_page,
                "pagination": {"page": 2, "total_pages": 2},
            },
        ]

        accounts = self.client.list()

        self.assertEqual(accounts, first_page + second_page)
        self.assertEqual(
            self.base.get.call_args_list,
            [
                call("/accounts", params={"page": 1}),
                call("/accounts", params={"page": 2}),
            ],
        )

    def test_list_preserves_filters_without_mutating_params(self):
        params = {"per_page": 50, "status": "active"}
        self.base.get.return_value = {
            "accounts": [{"id": "account-1"}],
            "pagination": {"page": 1, "total_pages": 1},
        }

        accounts = self.client.list(params=params)

        self.assertEqual(accounts, [{"id": "account-1"}])
        self.base.get.assert_called_once_with(
            "/accounts",
            params={"per_page": 50, "status": "active", "page": 1},
        )
        self.assertEqual(params, {"per_page": 50, "status": "active"})

    def test_api_client_passes_account_params_through(self):
        client = ApiClient("https://sure.example/api/v1", "test-key")
        client.accounts_client.list = Mock(return_value=[])
        params = {"per_page": 100}

        client.get_accounts(params=params)

        client.accounts_client.list.assert_called_once_with(params=params)


if __name__ == "__main__":
    unittest.main()
