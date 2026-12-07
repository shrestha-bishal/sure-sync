from fastapi import APIRouter, HTTPException
from core.models.stats import AppStats
from core.models.account import Account
from core.account_config import account_ref as make_account_ref
from core.services.account_service import (
    DuplicateAccountMapping,
    create_account,
    delete_account,
    get_account_by_ref,
    get_accounts as get_all_accounts,
    get_account_sync as get_all_account_sync,
    update_account,
)
from core.services.transaction_service import get_all_transactions
from core.config import DATA_PATH
from typing import Optional

router = APIRouter(prefix="/api")


def _account_response(account: Account) -> dict:
    return {
        **account.model_dump(),
        "account_ref": make_account_ref(account.bank_id, account.account_id),
    }


@router.get('/stats')
async def stats():
    return AppStats.load(DATA_PATH + "/stats.json")

@router.post("/accounts")
async def create_accounts(account: Account):
    try:
        create_account(account)
    except DuplicateAccountMapping as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"account": _account_response(account), "success": True}

@router.get("/accounts")
async def get_accounts():
    return [_account_response(account) for account in get_all_accounts()]

@router.get("/accounts/{account_ref}")
async def get_account(account_ref: str):
    account = get_account_by_ref(account_ref)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return _account_response(account)

@router.put("/accounts/{account_ref}")
async def edit_account(account_ref: str, account: Account):
    try:
        success = update_account(account_ref, account)
    except DuplicateAccountMapping as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not success:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"success": True}

@router.delete("/accounts/{account_ref}")
async def remove_account(account_ref: str):
    success = delete_account(account_ref)
    if not success:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"success": True}

@router.get("/transactions")
async def get_transactions(start_date: Optional[str] = None, end_date: Optional[str] = None):
    return get_all_transactions(start_date=start_date, end_date=end_date)

@router.get("/accounts-sync")
async def get_accounts_sync():
    return get_all_account_sync()