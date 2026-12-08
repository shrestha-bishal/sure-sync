from contextlib import contextmanager
from datetime import datetime
import os
import re
import logging
from urllib.parse import quote

_log_sink = None
_REDACTED = "[REDACTED]"


def redact_secrets(value) -> str:
    text = str(value)
    api_key = os.environ.get("API_KEY", "").strip()
    web_password = os.environ.get("WEB_PASSWORD", "").strip()
    secrets = [secret for secret in (api_key, web_password) if secret]

    try:
        from core.config import API_KEY

        if API_KEY:
            secrets.append(API_KEY)
    except Exception:
        pass

    for secret in dict.fromkeys(filter(None, secrets)):
        text = text.replace(secret, _REDACTED)
        text = text.replace(quote(secret, safe=""), _REDACTED)

    text = re.sub(
        r"(?i)\b(API[_-]?KEY|X-Api-Key)(?:\s*[:=]\s*|\s+)"
        r"[\"']?([A-Za-z0-9._~+/=-]+)[\"']?",
        lambda match: f"{match.group(1)}={_REDACTED}",
        text,
    )
    return text


class SecretRedactionFilter(logging.Filter):
    def filter(self, record):
        record.msg = redact_secrets(record.getMessage())
        record.args = ()
        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        return True


_secret_filter = SecretRedactionFilter()
_root_logger = logging.getLogger()
_root_logger.addFilter(_secret_filter)
for _handler in _root_logger.handlers:
    _handler.addFilter(_secret_filter)


def mask_identifier(value: str | int | None) -> str:
    if value is None or value == "":
        return ""
    value = str(value)
    if len(value) <= 4:
        return "xxx"
    return f"xxx{value[-4:]}"


def mask_account_ref(
    bank_id: str | int | None,
    account_id: str | int | None,
) -> str:
    return f"{mask_identifier(bank_id)}:{mask_identifier(account_id)}"


def log(msg):
    line = (
        f"{datetime.now().isoformat(timespec='seconds')} | "
        f"{redact_secrets(msg)}"
    )
    if _log_sink is None:
        print(line, flush=True)
    else:
        _log_sink(line)


def log_table(title, headings, rows):
    if _log_sink is not None and hasattr(_log_sink, "table"):
        _log_sink.table(title, headings, rows)
        return

    log(f"{title}:")
    widths = [
        max(len(headings[index]), *(len(row[index]) for row in rows))
        for index in range(len(headings))
    ]
    log("  ".join(
        heading.ljust(widths[index])
        for index, heading in enumerate(headings)
    ))
    log("  ".join("-" * width for width in widths))
    for row in rows:
        log("  ".join(
            value.ljust(widths[index])
            for index, value in enumerate(row)
        ))


@contextmanager
def use_log_sink(sink):
    global _log_sink
    previous_sink = _log_sink
    _log_sink = sink
    try:
        yield
    finally:
        _log_sink = previous_sink