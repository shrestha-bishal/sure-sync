import errno
import os
import tempfile
from contextlib import contextmanager
from datetime import date

import yaml

from core.config import CONFIG_PATH
from core.models.account import (
    Account,
    CsvImport,
    OpeningBalance,
    OpeningBalanceChoice,
    account_ref,
)


@contextmanager
def _file_lock(file_obj, exclusive: bool):
    try:
        import fcntl
    except ImportError:
        import msvcrt

        file_obj.seek(0)
        lock_mode = msvcrt.LK_LOCK if exclusive else msvcrt.LK_RLCK
        msvcrt.locking(file_obj.fileno(), lock_mode, 1)
        try:
            yield
        finally:
            file_obj.seek(0)
            msvcrt.locking(file_obj.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        lock_mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(file_obj.fileno(), lock_mode)
        try:
            yield
        finally:
            fcntl.flock(file_obj.fileno(), fcntl.LOCK_UN)


def _normalize_account(account: Account) -> Account:
    data = account.model_dump()
    if not data.get("bank_id"):
        data["bank_id"] = None
    csv_import = data.get("csv_import")
    if csv_import and isinstance(csv_import.get("filename_pattern"), str):
        csv_import["filename_pattern"] = csv_import["filename_pattern"].strip()
    return Account.model_validate(data)


def validate_dashboard_opening_balance_date(opening_balance) -> None:
    if (
        isinstance(opening_balance, OpeningBalance)
        and opening_balance.date >= date.today()
    ):
        raise ValueError("Opening balance date must be before today")


def accounts_with_non_past_opening_balance_date(
    accounts: list[Account],
) -> list[str]:
    return [
        account.account_ref
        for account in accounts
        if isinstance(account.opening_balance, OpeningBalance)
        and account.opening_balance.date >= date.today()
    ]


def _read_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
        with _file_lock(config_file, exclusive=False):
            config_file.seek(0)
            return yaml.safe_load(config_file)


def load_accounts() -> list[Account]:
    data = _read_config()
    if data is None:
        return []
    if not isinstance(data, dict):
        raise ValueError("Account config must be a YAML object")

    raw_accounts = data.get("accounts")
    if not isinstance(raw_accounts, list):
        raise ValueError("Account config must contain an 'accounts' list")

    accounts = []
    refs = set()
    for raw_account in raw_accounts:
        if isinstance(raw_account, dict):
            raw_account = dict(raw_account)
            if (
                raw_account.get("opening_balance") is None
                or raw_account.get("opening_balance") == ""
            ):
                raw_account["opening_balance"] = "none"
        account = _normalize_account(Account.model_validate(raw_account))
        if account.delivery_mode == "push" and not account.sure_account_id:
            raise ValueError("Each account mapping requires sure_account_id")

        ref = account_ref(account.bank_id, account.account_id)
        if ref in refs:
            raise ValueError(f"Duplicate account mapping for '{ref}'")
        refs.add(ref)
        accounts.append(account)

    return accounts


def accounts_missing_opening_balance() -> list[str]:
    data = _read_config()
    if data is None or not isinstance(data, dict):
        return []

    raw_accounts = data.get("accounts")
    if not isinstance(raw_accounts, list):
        return []

    return [
        account_ref(raw_account.get("bank_id"), raw_account["account_id"])
        for raw_account in raw_accounts
        if isinstance(raw_account, dict)
        and (
            "opening_balance" not in raw_account
            or raw_account.get("opening_balance") is None
            or raw_account.get("opening_balance") == ""
        )
    ]


def load_csv_templates() -> dict:
    data = _read_config()
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Account config must be a YAML object")

    templates = data.get("csv_templates", {})
    if templates is None:
        return {}
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    return templates


def _write_config(config: dict) -> None:
    serialized_config = yaml.safe_dump(
        config,
        sort_keys=False,
        allow_unicode=True,
    )

    config_directory = os.path.dirname(os.path.abspath(CONFIG_PATH))
    os.makedirs(config_directory, exist_ok=True)

    temporary_path = None
    use_direct_write = False
    try:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=config_directory,
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                temporary_file.write(serialized_config)

            try:
                os.replace(temporary_path, CONFIG_PATH)
                temporary_path = None
                use_direct_write = False
            except OSError as error:
                if error.errno not in {
                    errno.EBUSY,
                    errno.EXDEV,
                    errno.EACCES,
                    errno.EPERM,
                }:
                    raise
                use_direct_write = True
        except OSError as error:
            if error.errno not in {
                errno.EBUSY,
                errno.EXDEV,
                errno.EACCES,
                errno.EPERM,
            }:
                raise
            use_direct_write = True

        if use_direct_write:
            with open(CONFIG_PATH, "r+", encoding="utf-8") as config_file:
                with _file_lock(config_file, exclusive=True):
                    config_file.seek(0)
                    config_file.write(serialized_config)
                    config_file.truncate()
                    config_file.flush()
                    os.fsync(config_file.fileno())

    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _validate_csv_import_patterns(accounts: list[Account]) -> None:
    patterns = {}
    for account in accounts:
        if account.csv_import is None:
            continue
        pattern = account.csv_import.filename_pattern
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(
                f"Account '{account.account_ref}' requires a CSV filename pattern"
            )
        normalized_pattern = pattern.casefold()
        if normalized_pattern in patterns:
            raise ValueError(
                f"CSV filename pattern '{pattern}' is already assigned to "
                f"account '{patterns[normalized_pattern]}'"
            )
        patterns[normalized_pattern] = account.account_ref


def _load_config_for_update():
    try:
        config = _read_config()
    except FileNotFoundError:
        config = {}
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError("Account config must be a YAML object")
    return config


def save_accounts(accounts: list[Account]) -> None:
    refs = set()
    serialized_accounts = []
    normalized_accounts = []
    for account in accounts:
        account = _normalize_account(Account.model_validate(account))
        ref = account_ref(account.bank_id, account.account_id)
        if account.delivery_mode == "push" and not account.sure_account_id:
            raise ValueError("Each account mapping requires sure_account_id")
        if ref in refs:
            raise ValueError(f"Duplicate account mapping for '{ref}'")
        refs.add(ref)
        normalized_accounts.append(account)
        serialized_accounts.append(account.model_dump())

    _validate_csv_import_patterns(normalized_accounts)
    config = _load_config_for_update()
    config["accounts"] = serialized_accounts
    _write_config(config)


def save_csv_templates(templates: dict) -> None:
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    config = _load_config_for_update()
    config["csv_templates"] = templates
    _write_config(config)


def save_account_with_csv_template(
    account: Account,
    previous_account_ref: str | None,
    template_name: str,
    template: dict,
) -> dict:
    config = _load_config_for_update()
    raw_accounts = config.get("accounts", [])
    if not isinstance(raw_accounts, list):
        raise ValueError("Account config must contain an 'accounts' list")

    accounts = [
        _normalize_account(Account.model_validate(raw_account))
        for raw_account in raw_accounts
    ]
    selected_index = next(
        (
            index
            for index, existing in enumerate(accounts)
            if previous_account_ref is not None
            and existing.account_ref == previous_account_ref
        ),
        None,
    )
    if previous_account_ref is not None and selected_index is None:
        raise ValueError(f"Account '{previous_account_ref}' is not configured")

    previous_template_name = (
        accounts[selected_index].csv_import.template
        if selected_index is not None
        and accounts[selected_index].csv_import is not None
        else None
    )
    account = _normalize_account(Account.model_validate(account))
    new_account_ref = account.account_ref
    if any(
        existing.account_ref == new_account_ref
        for index, existing in enumerate(accounts)
        if index != selected_index
    ):
        raise ValueError(f"Duplicate account mapping for '{new_account_ref}'")

    filename_pattern = (
        account.csv_import.filename_pattern
        if account.csv_import is not None
        else None
    )
    if not isinstance(filename_pattern, str) or not filename_pattern.strip():
        raise ValueError("CSV filename pattern is required")
    filename_pattern = filename_pattern.strip()
    account = account.model_copy(
        update={
            "csv_import": CsvImport(
                template=template_name,
                filename_pattern=filename_pattern,
            )
        }
    )
    if selected_index is None:
        selected_index = len(accounts)
        accounts.append(account)
    else:
        accounts[selected_index] = account

    for index, existing in enumerate(accounts):
        if (
            index != selected_index
            and existing.csv_import is not None
            and existing.csv_import.template == template_name
        ):
            accounts[index] = existing.model_copy(update={"csv_import": None})
    _validate_csv_import_patterns(accounts)

    templates = config.get("csv_templates", {})
    if templates is None:
        templates = {}
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    if template_name in templates and template_name != previous_template_name:
        raise ValueError(f"CSV template '{template_name}' already exists")
    saved_template = dict(template)
    saved_template["account"] = new_account_ref
    saved_template.pop("filename_pattern", None)
    templates[template_name] = saved_template

    config["accounts"] = [item.model_dump() for item in accounts]
    config["csv_templates"] = templates
    _write_config(config)
    return saved_template


def save_csv_template_for_account(
    template_name: str,
    template: dict,
    selected_account_ref: str,
    opening_balance: OpeningBalanceChoice,
) -> dict:
    config = _load_config_for_update()
    raw_accounts = config.get("accounts")
    if not isinstance(raw_accounts, list):
        raise ValueError("Account config must contain an 'accounts' list")

    accounts = [
        _normalize_account(Account.model_validate(raw_account))
        for raw_account in raw_accounts
    ]
    selected_index = next(
        (
            index
            for index, account in enumerate(accounts)
            if account_ref(account.bank_id, account.account_id)
            == selected_account_ref
        ),
        None,
    )
    if selected_index is None:
        raise ValueError(
            f"Selected account '{selected_account_ref}' is not configured"
        )

    filename_pattern = template.get("filename_pattern")
    if not isinstance(filename_pattern, str) or not filename_pattern.strip():
        raise ValueError("CSV filename pattern is required")
    filename_pattern = filename_pattern.strip()

    saved_template = dict(template)
    saved_template["account"] = selected_account_ref
    saved_template.pop("filename_pattern", None)

    for index, account in enumerate(accounts):
        if (
            index != selected_index
            and account.csv_import is not None
            and account.csv_import.template == template_name
        ):
            accounts[index] = account.model_copy(
                update={"csv_import": None}
            )

    selected_account = accounts[selected_index]
    selected_account_data = selected_account.model_dump()
    selected_account_data["opening_balance"] = opening_balance
    selected_account_data["csv_import"] = CsvImport(
        template=template_name,
        filename_pattern=filename_pattern,
    )
    updated_account = Account.model_validate(selected_account_data)
    validate_dashboard_opening_balance_date(updated_account.opening_balance)
    accounts[selected_index] = _normalize_account(updated_account)
    _validate_csv_import_patterns(accounts)

    templates = config.get("csv_templates", {})
    if templates is None:
        templates = {}
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    templates[template_name] = saved_template

    config["accounts"] = [account.model_dump() for account in accounts]
    config["csv_templates"] = templates
    _write_config(config)
    return saved_template


def config_is_initialized() -> bool:
    if not os.path.isfile(CONFIG_PATH):
        return False
    with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
        return bool(config_file.read().strip())
