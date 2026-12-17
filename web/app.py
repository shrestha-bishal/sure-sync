import logging
import base64
import binascii
import hmac
import hashlib
import time
from urllib.parse import parse_qs, urlencode
from pathlib import Path
from decimal import Decimal
from core.helpers.logger import mask_account_ref, redact_secrets

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from core.clients.api_client import ApiClient
from core.config import API_URL, API_KEY
from core.config import (
    WEB_BIND_ADDRESS,
    WEB_PASSWORD,
    WEB_USERNAME,
)
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
from web.routes.api import (
    SUPPORTED_UPLOAD_EXTENSIONS,
    router as api_router,
)
from core.account_config import load_csv_templates
from core.services.account_service import get_accounts
from core.services.balance_service import get_balance
from core.services.transaction_service import get_transactions_page
from core.db import init_db
from datetime import datetime
from requests.exceptions import RequestException

app = FastAPI()
app.include_router(api_router)

SESSION_COOKIE = "sure_sync_session"
SESSION_MAX_AGE = 12 * 60 * 60
TRANSACTIONS_PAGE_SIZE = 25
TRANSACTIONS_SEARCH_LIMIT = 100


def _session_token():
    expires = int(time.time()) + SESSION_MAX_AGE
    username = base64.urlsafe_b64encode(
        WEB_USERNAME.encode("utf-8")
    ).decode("ascii").rstrip("=")
    payload = f"{username}.{expires}"
    signature = hmac.new(
        WEB_PASSWORD.encode("utf-8"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"


def _session_authorized(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return False
    try:
        payload, signature = token.rsplit(".", 1)
        username_part, expires_text = payload.rsplit(".", 1)
        expires = int(expires_text)
    except (ValueError, AttributeError):
        return False
    if expires < int(time.time()):
        return False
    expected = hmac.new(
        WEB_PASSWORD.encode("utf-8"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return False
    try:
        encoded = username_part + "=" * (-len(username_part) % 4)
        username = base64.urlsafe_b64decode(encoded).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    return hmac.compare_digest(username, WEB_USERNAME)


def validate_web_auth(host):
    username = WEB_USERNAME
    password = WEB_PASSWORD
    public_hosts = {"0.0.0.0", "::", "[::]"}

    if bool(username) != bool(password):
        raise RuntimeError(
            "WEB_USERNAME and WEB_PASSWORD must both be set for dashboard authentication."
        )
    if host.strip() in public_hosts and not (username and password):
        raise RuntimeError(
            "Dashboard refuses public binding without WEB_USERNAME and WEB_PASSWORD."
        )
    return bool(username and password)


def _basic_auth_authorized(request):
    authorization = request.headers.get("Authorization", "")
    scheme, separator, encoded = authorization.partition(" ")
    if not separator or scheme.lower() != "basic":
        return False
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return False
    username, separator, password = decoded.partition(":")
    if not separator:
        return False
    return (
        hmac.compare_digest(username, WEB_USERNAME)
        and hmac.compare_digest(password, WEB_PASSWORD)
    )


@app.middleware("http")
async def dashboard_authentication(request: Request, call_next):
    auth_enabled = bool(WEB_USERNAME and WEB_PASSWORD)
    path = request.url.path
    exempt_paths = (
        path == "/login"
        or path.startswith("/static/")
    )
    if auth_enabled and not exempt_paths:
        authorized = (
            _session_authorized(request)
            or _basic_auth_authorized(request)
        )
        if authorized:
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content={"detail": "Authentication required"},
            )
        return RedirectResponse(url="/login", status_code=303)
    return await call_next(request)

logger = logging.getLogger(__name__)
api_client = (
    ApiClient(base_url=API_URL, api_key=API_KEY)
    if API_URL and API_KEY
    else None
)

# Serve the static files for the dashboard
WEB_DIRECTORY = Path(__file__).parent
app.mount(
    "/static",
    StaticFiles(directory=WEB_DIRECTORY / "static"),
    name="static",
)
templates = Jinja2Templates(directory=WEB_DIRECTORY / "templates")

@app.on_event("startup")
def startup_event():
    validate_web_auth(WEB_BIND_ADDRESS)
    init_db()
    print("Database initialised successfully.")


@app.get("/login")
def login_page(request: Request, error: str = ""):
    if _session_authorized(request):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "error": "Invalid username or password" if error else "",
        },
        status_code=200,
    )


@app.post("/login")
async def login(request: Request):
    if not (WEB_USERNAME and WEB_PASSWORD):
        return RedirectResponse(url="/", status_code=303)
    body = (await request.body()).decode("utf-8")
    form = parse_qs(body)
    username = form.get("username", [""])[0]
    password = form.get("password", [""])[0]
    if (
        hmac.compare_digest(username, WEB_USERNAME)
        and hmac.compare_digest(password, WEB_PASSWORD)
    ):
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(
            key=SESSION_COOKIE,
            value=_session_token(),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
        return response
    return RedirectResponse(url="/login?error=invalid", status_code=303)


@app.post("/logout")
def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(key=SESSION_COOKIE)
    return response


def _sure_api_unavailable_message(error: Exception | None = None) -> str:
    if error is None:
        return (
            "Sure API is not configured. You can still manage mappings, "
            "but remote account details are unavailable."
        )
    return (
        f"Sure API is unavailable: {redact_secrets(error)}. You can still manage mappings, "
        "but remote account details are unavailable."
    )


def _fetch_sure_accounts():
    if api_client is None:
        return [], _sure_api_unavailable_message()

    try:
        return api_client.get_accounts(), None
    except RequestException as error:
        logger.warning("Unable to fetch Sure accounts (%s)", type(error).__name__)
        return [], _sure_api_unavailable_message(error)


# @app.get("/")
# def read_root():
#     return {"status": "online"}

@app.get("/")
def home(request: Request):
    sure_accounts, sure_api_error = _fetch_sure_accounts()
    accounts = get_accounts()
    sure_account_ids = {str(account["id"]) for account in sure_accounts}
    sure_account_names = {
        str(account["id"]): (
            f'{account["name"]} ({account["currency"]})'
            if account.get("currency")
            else str(account["name"])
        )
        for account in sure_accounts
    }
    push_accounts = [
        account for account in accounts
        if account.delivery_mode == "push"
    ]
    filtered_accounts = push_accounts if sure_api_error else [
        account
        for account in push_accounts
        if account.sure_account_id in sure_account_ids
    ]
    recent_transactions = {}
    dashboard_accounts = accounts
    mapped_accounts = [
        {
            "account_ref": a.account_ref,
            "sure_account_id": a.sure_account_id,
            "name": a.account_name
        }
        for a in accounts
    ]
    account_balances = {}
    for account in accounts:
        try:
            balance = get_balance(account.account_ref)
            account_balances[account.account_ref] = {
                "amount": (
                    format(balance.amount, "f")
                    if balance.amount is not None
                    else None
                ),
                "as_of": (
                    balance.as_of.isoformat()
                    if balance.as_of is not None
                    else None
                ),
                "source": balance.source,
            }
        except Exception:
            logger.exception(
                "Unable to load balance for account %s",
                account.account_ref,
            )
            account_balances[account.account_ref] = {
                "amount": None,
                "as_of": None,
                "source": "unknown",
            }
    for account in filtered_accounts:
        if sure_api_error:
            recent_transactions[account.sure_account_id] = "Unavailable"
            continue

        try:
            response = api_client.get_transactions(
                params={"account_id": account.sure_account_id}
            )
        except RequestException as error:
            logger.warning(
                "Unable to fetch Sure transactions (%s)",
                type(error).__name__,
            )
            sure_api_error = _sure_api_unavailable_message(error)
            recent_transactions[account.sure_account_id] = "Unavailable"
            continue

        txs = response.get("transactions", [])
        
        if txs:
            raw_date = txs[0].get("date")
            dt = datetime.fromisoformat(raw_date.replace('Z', '+00:00'))
            recent_transactions[account.sure_account_id] = dt.strftime(
                "%A, %b %d, %Y"
            )
        else:
            recent_transactions[account.sure_account_id] = None

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "sure_accounts": sure_accounts,
            "filtered_accounts": dashboard_accounts,
            "account_balances": account_balances,
            "recent_transactions": recent_transactions,
            "mapped_accounts": mapped_accounts,
            "sure_account_names": sure_account_names,
            "supported_upload_extensions": SUPPORTED_UPLOAD_EXTENSIONS,
            "sure_api_error": sure_api_error,
            "auth_enabled": bool(WEB_USERNAME and WEB_PASSWORD),
        }
    )
    
@app.get("/settings", response_class=HTMLResponse)
def settings(request: Request):
    return RedirectResponse(url="/settings/accounts")

@app.get("/transactions", response_class=HTMLResponse)
def transactions_page(request: Request):
    accounts = get_accounts()
    account_names = {
        account.account_ref: account.account_name
        for account in accounts
    }
    account_ref_masks = {
        account.account_ref: mask_account_ref(
            account.bank_id,
            account.account_id,
        )
        for account in accounts
    }
    search_query = request.query_params.get("q", "").strip()[
        :TRANSACTIONS_SEARCH_LIMIT
    ]

    try:
        requested_page = max(1, int(request.query_params.get("page", "1")))
    except ValueError:
        requested_page = 1

    matching_account_refs = []
    if search_query:
        normalized_query = search_query.casefold()
        matching_account_refs = [
            account.account_ref
            for account in accounts
            if normalized_query in " ".join(
                filter(None, (
                    account.account_name,
                    account.bank_name,
                    account.bank_id,
                    account.account_id,
                ))
            ).casefold()
        ]

    (
        transactions,
        total_count,
        current_page,
        total_pages,
    ) = get_transactions_page(
        search_query=search_query,
        matching_account_refs=matching_account_refs,
        page=requested_page,
        page_size=TRANSACTIONS_PAGE_SIZE,
    )
    formatted_amounts = [
        format(Decimal(transaction.amount), ",.2f")
        for transaction in transactions
    ]

    def page_url(page_number):
        parameters = {}
        if search_query:
            parameters["q"] = search_query
        parameters["page"] = page_number
        return f"/transactions?{urlencode(parameters)}"

    pagination_pages = []
    first_page = max(1, current_page - 2)
    last_page = min(total_pages, current_page + 2)
    if first_page > 1:
        pagination_pages.append({
            "number": 1,
            "url": page_url(1),
            "current": current_page == 1,
        })
        if first_page > 2:
            pagination_pages.append({"ellipsis": True})
    for page_number in range(first_page, last_page + 1):
        pagination_pages.append({
            "number": page_number,
            "url": page_url(page_number),
            "current": page_number == current_page,
        })
    if last_page < total_pages:
        if last_page < total_pages - 1:
            pagination_pages.append({"ellipsis": True})
        pagination_pages.append({
            "number": total_pages,
            "url": page_url(total_pages),
            "current": current_page == total_pages,
        })

    return templates.TemplateResponse(
        request=request,
        name="transactions.html",
        context={
            "transactions": transactions,
            "formatted_amounts": formatted_amounts,
            "account_names": account_names,
            "account_ref_masks": account_ref_masks,
            "search_query": search_query,
            "total_count": total_count,
            "current_page": current_page,
            "total_pages": total_pages,
            "first_result": (
                (current_page - 1) * TRANSACTIONS_PAGE_SIZE + 1
                if total_count
                else 0
            ),
            "last_result": min(
                current_page * TRANSACTIONS_PAGE_SIZE,
                total_count,
            ),
            "pagination_pages": pagination_pages,
            "previous_page_url": (
                page_url(current_page - 1) if current_page > 1 else None
            ),
            "next_page_url": (
                page_url(current_page + 1)
                if current_page < total_pages
                else None
            ),
            "auth_enabled": bool(WEB_USERNAME and WEB_PASSWORD),
        },
    )

@app.get("/formats", response_class=HTMLResponse)
def formats_page(request: Request):
    accounts_by_ref = {
        account.account_ref: account.account_name
        for account in get_accounts()
    }
    templates_by_name = load_csv_templates()
    csv_templates = []
    for name, template in templates_by_name.items():
        if not isinstance(template, dict):
            csv_templates.append({
                "name": name,
                "account_name": "Invalid template configuration",
                "currency": None,
                "filename_pattern": None,
            })
            continue
        csv_templates.append({
            "name": name,
            "account_name": accounts_by_ref.get(
                template.get("account"),
                "Account not configured",
            ),
            "currency": template.get("currency"),
            "filename_pattern": template.get("filename_pattern"),
        })

    return templates.TemplateResponse(
        request=request,
        name="formats.html",
        context={
            "built_in_formats": [
                {
                    "name": "OFX",
                    "extension": ".ofx",
                    "description": (
                        "Bank statements in .ofx format. Detected "
                        "automatically, nothing to set up."
                    ),
                },
                {
                    "name": "QFX",
                    "extension": ".qfx",
                    "description": (
                        "Bank statements in .qfx format (Quicken). Detected "
                        "automatically, nothing to set up."
                    ),
                },
            ],
            "csv_templates": csv_templates,
            "auth_enabled": bool(WEB_USERNAME and WEB_PASSWORD),
        },
    )

@app.get("/settings/accounts", response_class=HTMLResponse)
def accounts(request: Request):
    sure_accounts, sure_api_error = _fetch_sure_accounts()
    accounts = get_accounts()
    sure_account_names = {
        str(account["id"]): (
            f'{account["name"]} ({account["currency"]})'
            if account.get("currency")
            else str(account["name"])
        )
        for account in sure_accounts
    }
    for account in accounts:
        if account.delivery_mode == "push":
            sure_account_names.setdefault(
                account.sure_account_id,
                "Sure account unavailable",
            )
    return templates.TemplateResponse(
        request=request,
        name="accounts.html",
        context=
         {
            "sure_accounts": sure_accounts,
                "accounts": accounts,
                "sure_account_names": sure_account_names,
                "sure_api_error": sure_api_error,
                "auth_enabled": bool(WEB_USERNAME and WEB_PASSWORD),
         }
        )