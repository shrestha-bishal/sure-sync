import unittest
from unittest.mock import patch

from starlette.requests import Request

from web.app import home


def _request():
    path = "/"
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


class CsvTemplateEditorTests(unittest.TestCase):
    def test_import_account_is_a_required_single_select(self):
        with (
            patch("web.app._fetch_sure_accounts", return_value=([], None)),
            patch("web.app.get_accounts", return_value=[]),
        ):
            response = home(_request())

        html = response.body.decode("utf-8")
        self.assertIn("Imports to account", html)
        self.assertIn(
            '<select id="csv-template-account-select" required>',
            html,
        )
        select_markup = html.split(
            'id="csv-template-account-select"', 1
        )[1].split("</select>", 1)[0]
        self.assertNotIn("multiple", select_markup)
        self.assertNotIn('type="radio"', html)


if __name__ == "__main__":
    unittest.main()
