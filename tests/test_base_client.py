import unittest
from unittest.mock import Mock, patch

import requests

from core.clients.base_client import BaseClient


class BaseClientTests(unittest.TestCase):
    def test_get_retries_rate_limit_after_retry_after_delay(self):
        rate_limited = Mock(status_code=429, headers={"Retry-After": "7"})
        success = Mock(
            status_code=200,
            content=b'{"accounts": []}',
        )
        success.json.return_value = {"accounts": []}
        client = BaseClient("https://sure.example/api/v1", "test-key")

        with (
            patch(
                "core.clients.base_client.requests.get",
                side_effect=[rate_limited, success],
            ) as get,
            patch("core.clients.base_client.time.sleep") as sleep,
            patch("core.clients.base_client.log"),
        ):
            result = client.get("/accounts")

        self.assertEqual(result, {"accounts": []})
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(7.0)

    def test_get_uses_exponential_backoff_when_retry_after_is_missing(self):
        rate_limited = Mock(status_code=429, headers={})
        success = Mock(status_code=200, content=b"{}")
        success.json.return_value = {}
        client = BaseClient("https://sure.example/api/v1", "test-key")

        with (
            patch(
                "core.clients.base_client.requests.get",
                side_effect=[rate_limited, rate_limited, success],
            ),
            patch("core.clients.base_client.time.sleep") as sleep,
            patch("core.clients.base_client.log"),
        ):
            client.get("/accounts")

        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [1, 2],
        )

    def test_post_does_not_retry_rate_limit_response(self):
        rate_limited = Mock(status_code=429)
        rate_limited.raise_for_status.side_effect = requests.HTTPError(
            "429 Client Error"
        )
        client = BaseClient("https://sure.example/api/v1", "test-key")

        with (
            patch(
                "core.clients.base_client.requests.post",
                return_value=rate_limited,
            ) as post,
            self.assertRaises(requests.HTTPError),
        ):
            client.post("/transactions", json={"amount": 1})

        post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
