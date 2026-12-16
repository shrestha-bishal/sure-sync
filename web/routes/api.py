import csv
import io
import json
import logging
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from core.models.stats import AppStats
from core.models.account import Account
from core.account_config import (
    account_ref as make_account_ref,
    load_csv_templates,
    save_account_with_csv_template,
    save_csv_template_for_account,
    validate_dashboard_opening_balance_date,
)
from core.services.account_service import (
    DuplicateAccountMapping,
    create_account,
    delete_account,
    get_account_by_ref,
    get_accounts as get_all_accounts,
    get_account_sync as get_all_account_sync,
    update_account,
)
from core.services.balance_service import has_bank_reported_balance
from core.services.transaction_service import (
    get_all_transactions,
    get_transactions_updated_since,
)
from core.config import CONSUME_PATH, DATA_PATH
from typing import Optional
from worker.parsers.csv_parser import CsvParser, csv_metadata_path

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

MAX_UPLOAD_SIZE = 25 * 1024 * 1024
SUPPORTED_UPLOAD_EXTENSIONS = (".ofx", ".qfx", ".csv")
OPENING_BALANCE_CHOICE_ERROR = (
    "Enter a balance and date, or tick No opening balance"
)


def _dashboard_account_from_payload(
    payload: dict,
    previous_account_ref: str | None = None,
) -> Account:
    account_data = dict(payload)
    opening_balance = account_data.get("opening_balance")
    if opening_balance is None or opening_balance == "":
        previous_account = (
            get_account_by_ref(previous_account_ref)
            if previous_account_ref
            else None
        )
        account_data["opening_balance"] = "none"
        account = Account.model_validate(account_data)
        is_simplefin_switch = (
            previous_account is not None
            and previous_account.delivery_mode == "push"
            and account.delivery_mode == "simplefin"
            and not has_bank_reported_balance(account.account_ref)
        )
        if not is_simplefin_switch:
            raise ValueError(OPENING_BALANCE_CHOICE_ERROR)
    else:
        account = Account.model_validate(account_data)

    validate_dashboard_opening_balance_date(account.opening_balance)
    return account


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


async def _read_limited_body(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        if not content_length.isdecimal():
            raise HTTPException(status_code=400, detail="Invalid content length")
        if int(content_length) > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail="File exceeds the 25 MB upload limit",
            )

    chunks = []
    total_bytes = 0
    async for chunk in request.stream():
        total_bytes += len(chunk)
        if total_bytes > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail="File exceeds the 25 MB upload limit",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _csv_preview(content, filename, encoding, delimiter, skip_rows, account_column):
    try:
        text = content.decode(encoding)
    except (LookupError, UnicodeDecodeError) as error:
        raise HTTPException(
            status_code=400,
            detail=f"Unable to decode CSV using {encoding}",
        ) from error

    stream = io.StringIO(text)
    for _ in range(skip_rows):
        if stream.readline() == "":
            raise HTTPException(
                status_code=400,
                detail="Skip rows exceeds the number of CSV lines",
            )

    if not delimiter:
        sample = stream.read(8192)
        stream.seek(0)
        try:
            delimiter = csv.Sniffer().sniff(
                sample,
                delimiters=",;\t|",
            ).delimiter
        except csv.Error:
            delimiter = ","
    if len(delimiter) != 1 or delimiter in "\r\n":
        raise HTTPException(
            status_code=400,
            detail="CSV delimiter must be one character",
        )

    reader = csv.reader(stream, delimiter=delimiter)
    headers = next(reader, None)
    if not headers:
        raise HTTPException(status_code=400, detail="CSV header row is empty")
    headers = [header.strip() for header in headers]
    if any(not header for header in headers) or len(set(headers)) != len(headers):
        raise HTTPException(
            status_code=400,
            detail="CSV headers must be non-empty and unique",
        )
    if account_column and account_column not in headers:
        raise HTTPException(
            status_code=400,
            detail=f"CSV account column '{account_column}' was not found",
        )

    sample_rows = []
    sample_row_numbers = []
    account_values = set()
    account_index = headers.index(account_column) if account_column else None
    for row in reader:
        if not any(value.strip() for value in row):
            continue
        row_number = reader.line_num + skip_rows
        if len(sample_rows) < 10:
            sample_rows.append(row)
            sample_row_numbers.append(row_number)
        if account_index is not None and account_index < len(row):
            value = row[account_index].strip()
            if value:
                account_values.add(value)
                if len(account_values) > 250:
                    raise HTTPException(
                        status_code=400,
                        detail="CSV contains more than 250 distinct account values",
                    )

    return {
        "filename": filename,
        "delimiter": delimiter,
        "columns": headers,
        "sample_rows": sample_rows,
        "sample_row_numbers": sample_row_numbers,
        "account_values": sorted(account_values),
    }


@router.get("/csv-templates")
async def get_csv_templates():
    return {"templates": load_csv_templates()}


@router.post("/csv-preview")
async def preview_csv(
    request: Request,
    filename: str,
    encoding: str = "utf-8-sig",
    delimiter: str = "",
    skip_rows: int = 0,
    account_column: Optional[str] = None,
):
    _safe_upload_filename(filename)
    if Path(filename).suffix.lower() != ".csv":
        raise HTTPException(status_code=415, detail="CSV files are required")
    if skip_rows < 0:
        raise HTTPException(status_code=400, detail="skip_rows cannot be negative")

    content = await _read_limited_body(request)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty")

    return _csv_preview(
        content,
        filename,
        encoding,
        delimiter,
        skip_rows,
        account_column,
    )


@router.post("/csv-validation")
async def validate_csv_import(
    request: Request,
    filename: str,
    template_name: str,
    template: str,
    selected_account_ref: str = "",
):
    safe_filename = _safe_upload_filename(filename)
    if Path(safe_filename).suffix.lower() != ".csv":
        raise HTTPException(status_code=415, detail="CSV files are required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", template_name):
        raise HTTPException(status_code=400, detail="Invalid CSV template name")

    try:
        template_config = json.loads(template)
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=400, detail="Invalid CSV template data") from error
    if not isinstance(template_config, dict):
        raise HTTPException(status_code=400, detail="Invalid CSV template data")
    if (
        selected_account_ref
        and template_config.get("account") != selected_account_ref
    ):
        raise HTTPException(
            status_code=400,
            detail="Selected account does not match the template mapping",
        )

    configured_accounts = get_all_accounts()
    if selected_account_ref:
        account = next(
            (
                item
                for item in configured_accounts
                if item.account_ref == selected_account_ref
            ),
            None,
        )
        if account is None:
            raise HTTPException(status_code=404, detail="Selected account not found")
    elif configured_accounts:
        account = configured_accounts[0]
    else:
        raise HTTPException(status_code=422, detail="No configured accounts found")

    filename_pattern = template_config.get("filename_pattern")
    if not isinstance(filename_pattern, str) or not filename_pattern.strip():
        raise HTTPException(
            status_code=422,
            detail="A filename pattern is required",
        )
    if selected_account_ref:
        normalized_pattern = filename_pattern.strip().casefold()
        patterns = {normalized_pattern: account.account_ref}
        for configured_account in configured_accounts:
            configured_import = configured_account.csv_import
            if (
                configured_account.account_ref != account.account_ref
                and configured_import is not None
                and configured_import.template != template_name
            ):
                existing_pattern = configured_import.filename_pattern
                if not isinstance(existing_pattern, str) or not existing_pattern.strip():
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"Account '{configured_account.account_ref}' requires "
                            "a filename pattern"
                        ),
                    )
                normalized_existing = existing_pattern.strip().casefold()
                if normalized_existing in patterns:
                    assigned_account_ref = (
                        configured_account.account_ref
                        if normalized_existing == normalized_pattern
                        else patterns[normalized_existing]
                    )
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"Filename pattern '{existing_pattern.strip()}' is "
                            f"already assigned to account "
                            f"'{assigned_account_ref}'"
                        ),
                    )
                patterns[normalized_existing] = configured_account.account_ref

    content = await _read_limited_body(request)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty")

    with tempfile.TemporaryDirectory(prefix="sure-sync-csv-validation-") as temp_dir:
        file_path = Path(temp_dir) / safe_filename
        file_path.write_bytes(content)
        try:
            return CsvParser().parse(
                str(file_path),
                template_name,
                template_override=template_config,
                account_override=account,
                collect_errors=True,
                validate_account_identifier=bool(selected_account_ref),
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/csv-templates")
async def save_csv_template(payload: dict):
    name = payload.get("name")
    template = payload.get("template")
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",
        name,
    ):
        raise HTTPException(
            status_code=400,
            detail="Template name must use letters, numbers, hyphens, or underscores",
        )
    if not isinstance(template, dict):
        raise HTTPException(status_code=400, detail="A template definition is required")

    try:
        _validate_csv_template_definition(name, template)
        selected_account_ref = template.get("account")
        if not isinstance(selected_account_ref, str) or not selected_account_ref:
            raise ValueError(f"CSV template '{name}' requires a Sure account")
        opening_balance = payload.get("opening_balance")
        if opening_balance is None or opening_balance == "":
            raise ValueError(OPENING_BALANCE_CHOICE_ERROR)
        saved_template = save_csv_template_for_account(
            name,
            template,
            selected_account_ref,
            opening_balance,
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    return {"name": name, "template": saved_template, "success": True}


def _validate_csv_template_definition(name: str, template: dict) -> None:
    CsvParser._get_currency(name, template.get("currency"))
    columns = template.get("columns")
    if not isinstance(columns, dict):
        raise ValueError(f"CSV template '{name}' requires a columns mapping")
    amount = template.get("amount")
    if not isinstance(amount, dict):
        raise ValueError(f"CSV template '{name}' requires an amount mapping")
    amount_columns = CsvParser._get_amount_columns(name, amount)
    CsvParser._get_column_headers(name, columns, amount_columns)


@router.post("/accounts/save-with-csv-template")
async def save_account_with_csv_import(payload: dict):
    account_data = payload.get("account")
    template = payload.get("template")
    previous_account_ref = payload.get("previous_account_ref")
    if not isinstance(account_data, dict) or not isinstance(template, dict):
        raise HTTPException(
            status_code=400,
            detail="Account and CSV template settings are required",
        )
    if (
        previous_account_ref is not None
        and not isinstance(previous_account_ref, str)
    ):
        raise HTTPException(status_code=400, detail="Invalid previous account reference")

    try:
        account = _dashboard_account_from_payload(
            account_data,
            previous_account_ref,
        )
        if account.csv_import is None:
            raise ValueError("CSV imports must be enabled for this account")
        name = account.csv_import.template
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
            raise ValueError(
                "Template name must use letters, numbers, hyphens, or underscores"
            )
        _validate_csv_template_definition(name, template)
        saved_template = save_account_with_csv_template(
            account,
            previous_account_ref,
            name,
            template,
        )
    except ValueError as error:
        status_code = 409 if "Duplicate account mapping" in str(error) else 400
        raise HTTPException(status_code=status_code, detail=str(error)) from error

    return {"template": saved_template, "success": True}


@router.post("/uploads")
async def upload_file(
    request: Request,
    filename: str,
    csv_template: Optional[str] = None,
):
    safe_filename = _safe_upload_filename(filename)
    is_csv = Path(safe_filename).suffix.lower() == ".csv"
    if is_csv and not csv_template:
        raise HTTPException(
            status_code=422,
            detail="Choose a CSV template before uploading this file",
        )
    if not is_csv and csv_template:
        raise HTTPException(
            status_code=400,
            detail="CSV templates can only be used with CSV files",
        )
    if is_csv and csv_template not in load_csv_templates():
        raise HTTPException(
            status_code=422,
            detail=f"CSV template '{csv_template}' is not configured",
        )

    temporary_path = None
    metadata_temporary_path = None
    metadata_destination = None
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
            content_length = request.headers.get("content-length")
            if content_length:
                if not content_length.isdecimal():
                    raise HTTPException(
                        status_code=400,
                        detail="Invalid content length",
                    )
                if int(content_length) > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File exceeds the 25 MB upload limit",
                    )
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
        if is_csv:
            try:
                CsvParser().parse(
                    temporary_path,
                    csv_template,
                )
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

            metadata_destination = csv_metadata_path(destination)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix=".upload-metadata-",
                dir=CONSUME_PATH,
                delete=False,
            ) as metadata_file:
                metadata_temporary_path = metadata_file.name
                json.dump(
                    {
                        "csv_template": csv_template,
                        "original_filename": safe_filename,
                    },
                    metadata_file,
                )
            os.replace(metadata_temporary_path, metadata_destination)
            metadata_temporary_path = None

        os.replace(temporary_path, destination)
        temporary_path = None
        metadata_destination = None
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
        if (
            metadata_temporary_path
            and os.path.exists(metadata_temporary_path)
        ):
            try:
                os.unlink(metadata_temporary_path)
            except OSError:
                logger.exception("Unable to remove incomplete upload metadata")
        if metadata_destination and os.path.exists(metadata_destination):
            try:
                os.unlink(metadata_destination)
            except OSError:
                logger.exception("Unable to remove orphaned upload metadata")

    response = {"filename": safe_filename, "status": "uploaded"}
    if is_csv:
        response["csv_template"] = csv_template
    return response


@router.get('/stats')
async def stats():
    return AppStats.load(DATA_PATH + "/stats.json")

@router.post("/accounts")
async def create_accounts(payload: dict):
    try:
        account = _dashboard_account_from_payload(payload)
        create_account(account)
    except DuplicateAccountMapping as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"account": _account_response(account), "success": True}

@router.get("/accounts")
async def get_accounts():
    return [_account_response(account) for account in get_all_accounts()]

@router.get("/accounts/{account_ref}")
async def get_account(account_ref: str):
    account = get_account_by_ref(account_ref)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return {
        **_account_response(account),
        "has_bank_reported_balance": has_bank_reported_balance(
            account.account_ref
        ),
    }

@router.put("/accounts/{account_ref}")
async def edit_account(account_ref: str, payload: dict):
    try:
        account = _dashboard_account_from_payload(payload, account_ref)
        success = update_account(account_ref, account)
    except DuplicateAccountMapping as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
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

@router.get("/transactions/snapshot")
async def get_transactions_snapshot():
    cursor = datetime.now(timezone.utc)
    return {
        "transactions": get_all_transactions(),
        "cursor": cursor,
    }

@router.get("/transactions/updates")
async def get_transaction_updates(since: datetime):
    cursor = datetime.now(timezone.utc)
    return {
        "transactions": get_transactions_updated_since(since),
        "cursor": cursor,
    }

@router.get("/accounts-sync")
async def get_accounts_sync():
    return get_all_account_sync()