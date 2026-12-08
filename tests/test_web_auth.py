import base64
import unittest
from unittest.mock import patch
from starlette.requests import Request

from web.app import (
    _session_authorized,
    _session_token,
    _basic_auth_authorized,
    validate_web_auth,
)


def _request_with_credentials(username, password):
    encoded = base64.b64encode(
        f"{username}:{password}".encode("utf-8")
    ).decode("ascii")
    return Request({
        "type": "http",
        "headers": [(b"authorization", f"Basic {encoded}".encode("ascii"))],
    })


class WebAuthenticationTests(unittest.TestCase):
    def test_signed_session_cookie_is_validated(self):
        with (
            patch("web.app.WEB_USERNAME", "admin"),
            patch("web.app.WEB_PASSWORD", "secret"),
        ):
            token = _session_token()
            request = Request({
                "type": "http",
                "headers": [(b"cookie", f"sure_sync_session={token}".encode("ascii"))],
            })
            self.assertTrue(_session_authorized(request))

            tampered = Request({
                "type": "http",
                "headers": [(
                    b"cookie",
                    f"sure_sync_session={token[:-1]}x".encode("ascii"),
                )],
            })
            self.assertFalse(_session_authorized(tampered))

    def test_loopback_binding_allows_no_credentials(self):
        with (
            patch("web.app.WEB_USERNAME", ""),
            patch("web.app.WEB_PASSWORD", ""),
        ):
            self.assertFalse(validate_web_auth("127.0.0.1"))

    def test_partial_credentials_are_rejected(self):
        with (
            patch("web.app.WEB_USERNAME", "admin"),
            patch("web.app.WEB_PASSWORD", ""),
        ):
            with self.assertRaisesRegex(RuntimeError, "must both be set"):
                validate_web_auth("127.0.0.1")

    def test_public_binding_requires_credentials(self):
        with (
            patch("web.app.WEB_USERNAME", ""),
            patch("web.app.WEB_PASSWORD", ""),
        ):
            with self.assertRaisesRegex(RuntimeError, "refuses public binding"):
                validate_web_auth("0.0.0.0")

    def test_basic_auth_requires_matching_credentials(self):
        with (
            patch("web.app.WEB_USERNAME", "admin"),
            patch("web.app.WEB_PASSWORD", "secret"),
        ):
            self.assertTrue(
                _basic_auth_authorized(
                    _request_with_credentials("admin", "secret")
                )
            )
            self.assertFalse(
                _basic_auth_authorized(
                    _request_with_credentials("admin", "wrong")
                )
            )


if __name__ == "__main__":
    unittest.main()
