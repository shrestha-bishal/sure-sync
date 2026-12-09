import logging
import os
import re
import tempfile
import uuid
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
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
from core.config import CONSUME_PATH, DATA_PATH
from typing import Optional

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

MAX_UPLOAD_SIZE = 25 * 1024 * 1024
SUPPORTED_UPLOAD_EXTENSIONS = (".ofx", ".qfx")


def _account_response(account: Account) -> dict:
    return {
        **account.model_dump(),
        "account_ref": make_account_ref(account.bank_id, account.account_id),
    }


def _safe_upload_filename(filename: str) -> str:
    filename = os.path.basename(filename.replace("\\", "/")).strip()
    if not filename or "\x00" in filename:
        raise HTTPException(status_code=400, detail="A valid filename is required")

    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_UPLOAD_EXTENSIONS:
        supported = ", ".join(SUPPORTED_UPLOAD_EXTENSIONS)
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type. Supported formats: {supported}",
        )

    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(filename).stem)
    stem = stem.strip(" .")[:120] or "upload"
    return f"{stem}{extension}"


@router.post("/uploads")
async def upload_file(request: Request, filename: str):
    safe_filename = _safe_upload_filename(filename)
    content_length = request.headers.get("content-length")
    if content_length:
        if not content_length.isdecimal():
            raise HTTPException(status_code=400, detail="Invalid content length")
        if int(content_length) > MAX_UPLOAD_SIZE:
            raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit")

    temporary_path = None
    total_bytes = 0
    try:
        os.makedirs(CONSUME_PATH, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".upload-",
            dir=CONSUME_PATH,
            delete=False,
        ) as temporary_file:
            temporary_path = temporary_file.name
            async for chunk in request.stream():
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File exceeds the 25 MB upload limit",
                    )
                temporary_file.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty")

        stored_filename = f"{uuid.uuid4().hex}-{safe_filename}"
        destination = os.path.join(CONSUME_PATH, stored_filename)
        os.replace(temporary_path, destination)
        temporary_path = None
    except HTTPException:
        raise
    except OSError as error:
        logger.exception("Unable to save dashboard upload")
        raise HTTPException(
            status_code=500,
            detail="Unable to save the uploaded file",
        ) from error
    finally:
        if temporary_path and os.path.exists(temporary_path):
            try:
                os.unlink(temporary_path)
            except OSError:
                logger.exception("Unable to remove incomplete dashboard upload")

    return {"filename": safe_filename, "status": "uploaded"}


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