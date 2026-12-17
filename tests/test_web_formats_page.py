import unittest
from unittest.mock import patch

from core.models.account import Account
from starlette.requests import Request

from web.app import formats_page


def _request():
    path = "/formats"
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


class FormatsPageTests(unittest.TestCase):
    def test_formats_page_lists_builtin_formats_and_csv_templates(self):
        account = Account(
            sure_account_id="sure-123",
            bank_name="Example Bank",
            account_id="123456",
            account_name="Everyday",
            bank_id="example-bank",
        )
        with (
            patch("web.app.get_accounts", return_value=[account]),
            patch(
                "web.app.load_csv_templates",
                return_value={
                    "checking": {
                        "account": account.account_ref,
                        "currency": "AUD",
                        "filename_pattern": "checking-*.csv",
                    },
                    "savings": {
                        "account": account.account_ref,
                        "currency": "AUD",
                        "filename_pattern": "savings-*.csv",
                    },
                },
            ),
        ):
            response = formats_page(_request())

        html = response.body.decode("utf-8")
        self.assertIn('class="app-page-header"', html)
        self.assertIn('class="app-page formats-page"', html)
        self.assertIn('aria-label="Supported formats and CSV templates"', html)
        self.assertIn('class="app-card format-card"', html)
        self.assertEqual(html.count('class="app-card format-card csv-template-card"'), 1)
        self.assertIn('class="app-badge app-badge-pill app-badge-neutral"', html)
        self.assertIn('app-badge-pill app-badge-neutral">CSV templates</span>', html)
        self.assertIn(
            "Spreadsheet exports from your bank. Each bank lays them out "
            "differently, so you set up a template for each.",
            html,
        )
        self.assertIn(
            "Each template is matched by filename and imports to one account.",
            html,
        )
        self.assertNotIn('class="csv-template-list"', html)
        self.assertNotIn(">Built-in formats</h2>", html)
        self.assertNotIn(">CSV templates</h2>", html)
        self.assertIn("OFX", html)
        self.assertIn(".ofx", html)
        self.assertIn(
            "Bank statements in .ofx format. Detected automatically, "
            "nothing to set up.",
            html,
        )
        self.assertIn("QFX", html)
        self.assertIn(".qfx", html)
        self.assertIn(
            "Bank statements in .qfx format (Quicken). Detected "
            "automatically, nothing to set up.",
            html,
        )
        self.assertIn("Duplicates are skipped if they're already in Sure.", html)
        self.assertIn("Extension: .csv", html)
        self.assertIn("CSV template", html)
        self.assertNotIn("checking", html)
        self.assertNotIn("savings", html)
        self.assertNotIn("Everyday", html)
        self.assertNotIn("AUD", html)
        self.assertIn('href="/formats"', html)
        self.assertIn('aria-current="page"', html)

    def test_formats_page_shows_empty_template_state(self):
        with (
            patch("web.app.get_accounts", return_value=[]),
            patch("web.app.load_csv_templates", return_value={}),
        ):
            response = formats_page(_request())

        html = response.body.decode("utf-8")
        self.assertIn(
            "Spreadsheet exports from your bank. Each bank lays them out "
            "differently, so you set up a template for each.",
            html,
        )
        self.assertNotIn("No CSV templates yet", html)


if __name__ == "__main__":
    unittest.main()
