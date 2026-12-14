import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse


_CREDENTIAL_HASH_ITERATIONS = 200_000
_CONNECTION_ID = "sure-sync-prototype-connection"
_ORGANIZATION_ID = "sure-sync-prototype-org"
_BALANCE_DATE = int(
    datetime(2026, 12, 14, tzinfo=timezone.utc).timestamp()
)
_SAMPLE_ACCOUNTS = (
    {
        "id": "sure-sync-prototype-account",
        "name": "Sure Sync Prototype Account",
        "balance": "1064.70",
        "transactions": (
            {
                "id": "sure-sync-prototype-txn-001",
                "posted": int(datetime(2026, 12, 3, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-12.50",
                "description": "Prototype grocery purchase",
            },
            {
                "id": "sure-sync-prototype-txn-002",
                "posted": int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "125.00",
                "description": "Prototype salary deposit",
            },
            {
                "id": "sure-sync-prototype-txn-003",
                "posted": int(datetime(2026, 12, 12, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-47.80",
                "description": "Prototype utility bill",
            },
        ),
    },
    {
        "id": "sure-sync-prototype-savings",
        "name": "Sure Sync Savings Account",
        "balance": "5390.01",
        "transactions": (
            {
                "id": "sure-sync-prototype-savings-txn-001",
                "posted": int(datetime(2026, 12, 3, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-85.00",
                "description": "Prototype savings transfer",
            },
            {
                "id": "sure-sync-prototype-savings-txn-002",
                "posted": int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "1500.00",
                "description": "Prototype savings deposit",
            },
            {
                "id": "sure-sync-prototype-savings-txn-003",
                "posted": int(datetime(2026, 12, 12, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-24.99",
                "description": "Prototype account fee",
            },
        ),
    },
    {
        "id": "sure-sync-prototype-travel",
        "name": "Sure Sync Travel Account",
        "balance": "1725.00",
        "transactions": (
            {
                "id": "sure-sync-prototype-travel-txn-001",
                "posted": int(datetime(2026, 12, 3, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "1000.00",
                "description": "Prototype travel budget transfer",
            },
            {
                "id": "sure-sync-prototype-travel-txn-002",
                "posted": int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-215.50",
                "description": "Prototype accommodation",
            },
            {
                "id": "sure-sync-prototype-travel-txn-003",
                "posted": int(datetime(2026, 12, 12, 12, tzinfo=timezone.utc).timestamp()),
                "amount": "-59.50",
                "description": "Prototype transit fare",
            },
        ),
    },
)


def _normalize_public_base_url(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A SimpleFIN public base URL is required")

    parsed = urlsplit(value.strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "SimpleFIN public base URL must be an http or https origin"
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def _hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _CREDENTIAL_HASH_ITERATIONS,
    ).hex()


class SimpleFINStore:
    def __init__(self, data_directory):
        self.path = Path(data_directory) / "simplefin-state.json"
        self._lock = threading.RLock()

    def _read(self):
        if not self.path.exists():
            return {"claim_tokens": [], "credentials": []}

        if os.name != "nt":
            self.path.chmod(0o600)
        try:
            with self.path.open("r", encoding="utf-8") as state_file:
                state = json.load(state_file)
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError("Unable to read SimpleFIN state") from error

        if (
            not isinstance(state, dict)
            or not isinstance(state.get("claim_tokens"), list)
            or not isinstance(state.get("credentials"), list)
        ):
            raise RuntimeError("SimpleFIN state file has an invalid format")
        return state

    def _write(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=".simplefin-state-",
                suffix=".tmp",
                delete=False,
            ) as state_file:
                temporary_path = Path(state_file.name)
                json.dump(state, state_file, separators=(",", ":"))
                state_file.flush()
                os.fsync(state_file.fileno())

            if os.name != "nt":
                temporary_path.chmod(0o600)
            os.replace(temporary_path, self.path)
            if os.name != "nt":
                self.path.chmod(0o600)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

    def issue_claim_token(self, public_base_url):
        public_base_url = _normalize_public_base_url(public_base_url)
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()

        with self._lock:
            state = self._read()
            state["claim_tokens"].append(token_hash)
            self._write(state)

        claim_url = f"{public_base_url}/simplefin/claim/{token}"
        return base64.b64encode(claim_url.encode("utf-8")).decode("ascii")

    def claim(self, token, public_base_url):
        public_base_url = _normalize_public_base_url(public_base_url)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        username = secrets.token_urlsafe(16)
        password = secrets.token_urlsafe(32)
        salt = secrets.token_bytes(16)

        with self._lock:
            state = self._read()
            if token_hash not in state["claim_tokens"]:
                return None

            state["claim_tokens"].remove(token_hash)
            state["credentials"].append({
                "username_hash": hashlib.sha256(
                    username.encode("utf-8")
                ).hexdigest(),
                "password_salt": salt.hex(),
                "password_hash": _hash_password(password, salt),
            })
            self._write(state)

        parsed_base_url = urlsplit(public_base_url)
        return (
            f"{parsed_base_url.scheme}://{username}:{password}@"
            f"{parsed_base_url.netloc}/simplefin"
        )

    def authenticate(self, authorization):
        if not isinstance(authorization, str):
            return False
        scheme, separator, encoded = authorization.partition(" ")
        if not separator or scheme.lower() != "basic":
            return False

        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode(
                "utf-8"
            )
        except (ValueError, UnicodeDecodeError):
            return False
        username, separator, password = decoded.partition(":")
        if not separator:
            return False

        username_hash = hashlib.sha256(username.encode("utf-8")).hexdigest()
        with self._lock:
            credentials = self._read()["credentials"]
        for credential in credentials:
            if not hmac.compare_digest(
                username_hash,
                credential.get("username_hash", ""),
            ):
                continue
            try:
                salt = bytes.fromhex(credential["password_salt"])
                expected_hash = credential["password_hash"]
            except (KeyError, TypeError, ValueError):
                continue
            actual_hash = _hash_password(password, salt)
            return hmac.compare_digest(actual_hash, expected_hash)
        return False


def _simplefin_account_set(
    public_base_url,
    start_date=None,
    end_date=None,
    balances_only=False,
):
    simplefin_url = f"{public_base_url}/simplefin"
    accounts = []
    for sample_account in _SAMPLE_ACCOUNTS:
        transactions = [
            dict(transaction)
            for transaction in sample_account["transactions"]
            if (start_date is None or transaction["posted"] >= start_date)
            and (end_date is None or transaction["posted"] < end_date)
        ]
        if balances_only:
            transactions = []
        accounts.append({
            "id": sample_account["id"],
            "name": sample_account["name"],
            "conn_id": _CONNECTION_ID,
            "conn_name": "Sure Sync Prototype",
            "org": {
                "domain": "sure-sync.local",
                "sfin-url": simplefin_url,
            },
            "currency": "AUD",
            "balance": sample_account["balance"],
            "balance-date": _BALANCE_DATE,
            "transactions": transactions,
        })

    return {
        "errlist": [],
        "errors": [],
        "connections": [{
            "conn_id": _CONNECTION_ID,
            "name": "Sure Sync Prototype",
            "org_id": _ORGANIZATION_ID,
            "org_url": "https://sure-sync.local",
            "sfin_url": simplefin_url,
        }],
        "accounts": accounts,
    }


def create_simplefin_app(data_directory, public_base_url):
    public_base_url = _normalize_public_base_url(public_base_url)
    store = SimpleFINStore(data_directory)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/simplefin/info")
    async def get_info():
        return {"versions": ["2"]}

    @app.post("/simplefin/claim/{token}")
    async def claim_token(token: str):
        access_url = store.claim(token, public_base_url)
        if access_url is None:
            raise HTTPException(status_code=403, detail="Invalid or used claim token")
        return PlainTextResponse(
            access_url,
            headers={"Cache-Control": "no-store"},
        )

    def require_credentials(request: Request):
        if not store.authenticate(request.headers.get("authorization")):
            raise HTTPException(status_code=403, detail="Authentication failed")

    @app.get("/simplefin/accounts")
    async def get_accounts(
        start_date: int | None = Query(default=None, alias="start-date"),
        end_date: int | None = Query(default=None, alias="end-date"),
        version: str = Query(default="2"),
        balances_only: bool = Query(default=False, alias="balances-only"),
        _: None = Depends(require_credentials),
    ):
        if version not in {"1", "2"}:
            raise HTTPException(status_code=400, detail="Unsupported SimpleFIN version")
        return JSONResponse(
            content=_simplefin_account_set(
                public_base_url,
                start_date=start_date,
                end_date=end_date,
                balances_only=balances_only,
            ),
            headers={"Cache-Control": "no-store"},
        )

    return app


def create_setup_token(data_directory, public_base_url):
    return SimpleFINStore(data_directory).issue_claim_token(public_base_url)


def serve_simplefin(data_directory, public_base_url, host, port):
    import uvicorn

    app = create_simplefin_app(data_directory, public_base_url)
    uvicorn.run(
        app,
        host=host,
        port=port,
        access_log=False,
    )
