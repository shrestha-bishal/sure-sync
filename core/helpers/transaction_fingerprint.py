import hashlib
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal


def canonical_amount(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Transaction amount must be finite")
    normalized = format(amount.normalize(), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def signed_amount(value, nature):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Transaction amount must be finite")
    amount = abs(amount)
    if nature == "expense":
        amount = -amount
    elif nature != "income":
        raise ValueError(f"Unsupported transaction nature: {nature}")
    return format(amount, "f")


def transaction_fingerprint(
    account_ref,
    transaction_date,
    amount,
    currency,
    description,
    payee=None,
    occurrence=1,
    source_transaction_id=None,
):
    if source_transaction_id:
        identity = [
            "v1",
            account_ref,
            "source-id",
            _normalize_text(source_transaction_id),
        ]
    else:
        identity = [
            "v1",
            account_ref,
            _normalize_date(transaction_date),
            canonical_amount(amount),
            (currency or "").strip().upper(),
            _normalize_text(description),
            _normalize_text(payee),
            int(occurrence),
        ]

    encoded = json.dumps(
        identity,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"v1:{digest}"


def _normalize_text(value):
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(value))
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _normalize_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]
