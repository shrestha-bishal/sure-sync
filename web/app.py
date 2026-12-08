import logging
from pathlib import Path
from core.helpers.logger import redact_secrets

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from core.clients.api_client import ApiClient
from core.config import API_URL, API_KEY
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
from web.routes.api import router as api_router
from core.services.account_service import get_accounts
from core.db import init_db
from datetime import datetime
from requests.exceptions import RequestException

app = FastAPI()
app.include_router(api_router)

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
    init_db()
    print("Database initialised successfully.")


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
    filtered_accounts = accounts if sure_api_error else [
        account
        for account in accounts
        if account.sure_account_id in sure_account_ids
    ]
    recent_transactions = {}
    mapped_accounts = [
        {
            "account_ref": a.account_ref,
            "sure_account_id": a.sure_account_id,
            "name": a.account_name
        }
        for a in accounts
    ]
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
            "filtered_accounts": filtered_accounts,
            "recent_transactions": recent_transactions,
            "mapped_accounts": mapped_accounts,
            "sure_api_error": sure_api_error,
        }
    )
    
@app.get("/settings", response_class=HTMLResponse)
def settings(request: Request):
    return RedirectResponse(url="/settings/accounts")

@app.get("/settings/accounts", response_class=HTMLResponse)
def accounts(request: Request):
    sure_accounts, sure_api_error = _fetch_sure_accounts()
    accounts = get_accounts()
    sure_account_names = {
        str(account["id"]): account["name"]
        for account in sure_accounts
    }
    for account in accounts:
        sure_account_names.setdefault(
            account.sure_account_id,
            f"Sure account ID {account.sure_account_id}",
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
         }
        )