import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from web.routes import api as web_api
from worker.handlers.transaction_file_handler import TransactionFileHandler


def _request_with_body(body, headers=()):
    messages = [{
        "type": "http.request",
        "body": body,
        "more_body": False,
    }]

    async def receive():
        return messages.pop(0)

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/uploads",
            "raw_path": b"/api/uploads",
            "query_string": b"",
            "headers": list(headers),
            "server": ("testserver", 80),
            "client": ("testclient", 123),
        },
        receive,
    )


class WebUploadTests(unittest.TestCase):
    def test_upload_saves_ofx_to_consume_folder_without_using_client_path(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"OFX contents")
            with patch.object(web_api, "CONSUME_PATH", consume_dir):
                result = asyncio.run(
                    web_api.upload_file(request, filename="../../statement.ofx")
                )

            filenames = os.listdir(consume_dir)
            self.assertEqual(len(filenames), 1)
            self.assertTrue(filenames[0].endswith("-statement.ofx"))
            self.assertFalse(filenames[0].startswith("."))
            self.assertEqual(result, {
                "filename": "statement.ofx",
                "status": "uploaded",
            })
            with open(os.path.join(consume_dir, filenames[0]), "rb") as uploaded:
                self.assertEqual(uploaded.read(), b"OFX contents")

    def test_upload_accepts_qfx_files(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"QFX contents")
            with patch.object(web_api, "CONSUME_PATH", consume_dir):
                result = asyncio.run(
                    web_api.upload_file(request, filename="statement.qfx")
                )

            filenames = os.listdir(consume_dir)
            self.assertEqual(len(filenames), 1)
            self.assertTrue(filenames[0].endswith("-statement.qfx"))
            self.assertEqual(result, {
                "filename": "statement.qfx",
                "status": "uploaded",
            })

    def test_upload_rejects_unsupported_extensions(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            request = _request_with_body(b"CSV contents")
            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                self.assertRaises(HTTPException) as error,
            ):
                asyncio.run(web_api.upload_file(request, filename="statement.csv"))

            self.assertEqual(error.exception.status_code, 415)
            self.assertEqual(os.listdir(consume_dir), [])

    def test_upload_rejects_empty_and_over_limit_files(self):
        with tempfile.TemporaryDirectory() as consume_dir:
            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                self.assertRaises(HTTPException) as empty_error,
            ):
                asyncio.run(
                    web_api.upload_file(
                        _request_with_body(b""),
                        filename="empty.ofx",
                    )
                )

            self.assertEqual(empty_error.exception.status_code, 400)
            self.assertEqual(os.listdir(consume_dir), [])

            with (
                patch.object(web_api, "CONSUME_PATH", consume_dir),
                patch.object(web_api, "MAX_UPLOAD_SIZE", 4),
                self.assertRaises(HTTPException) as size_error,
            ):
                asyncio.run(
                    web_api.upload_file(
                        _request_with_body(b"12345"),
                        filename="large.ofx",
                    )
                )

            self.assertEqual(size_error.exception.status_code, 413)
            self.assertEqual(os.listdir(consume_dir), [])

    def test_worker_processes_ofx_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/uploaded.ofx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/uploaded.ofx")

    def test_worker_processes_qfx_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/uploaded.qfx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/uploaded.qfx")

    def test_worker_processes_csv_files_moved_into_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/.upload-temp",
            dest_path="consume/checking-june.csv",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_called_once_with("consume/checking-june.csv")

    def test_worker_ignores_ofx_files_moved_out_of_watch_folder(self):
        process_file = unittest.mock.Mock()
        handler = TransactionFileHandler(process_file)
        event = SimpleNamespace(
            is_directory=False,
            src_path="consume/uploaded.ofx",
            dest_path="consume/processed/uploaded.ofx",
        )

        with patch("worker.handlers.transaction_file_handler.time.sleep"):
            handler.on_moved(event)

        process_file.assert_not_called()


if __name__ == "__main__":
    unittest.main()
